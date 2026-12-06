import json
import os
from contextlib import ExitStack

import psycopg
import pytest
from app.industrial.seed import stable_id
from app.industrial.worker import claim, run_once
from test_orchestration import Case, connect

pytestmark = pytest.mark.skipif(
    os.getenv("PUSULA_PG_TESTS") != "1", reason="requires real PostgreSQL"
)


@pytest.fixture
def discovery_case(pg, tmp_path):
    with ExitStack() as stack:
        yield Case(pg, stack, tmp_path)


def discover(case):
    view = case.detail()
    assert case.cmd("approve_discovery", snapshot=view["snapshot"]).status_code == 200
    assert case.cmd("start").status_code == 200
    assert run_once(case.worker()) == "recorded"
    assert case.detail()["status"] == "reapproval_required"
    response = case.web.get(case.path + "/discovery")
    assert response.status_code == 200
    return response.json()


def test_dynamic_catalog_evidence_and_no_communication(
    discovery_case, record_testsuite_property
):
    case = discovery_case
    results = discover(case)
    by_id = {r["supplier_id"]: r for r in results}
    assert by_id["A"]["technical_status"] == "compatible"
    assert (
        by_id["B"]["technical_status"] == "verify"
        and "tolerance" in by_id["B"]["evidence"]["missing"]
    )
    assert (
        by_id["mar"]["evidence"]["localOrders"] > 0
        and not by_id["mar"]["contact_eligible"]
    )
    assert sum(r["contact_eligible"] for r in results) == 30
    assert not any(
        k in json.dumps(results) for k in ('"price"', '"stock"', '"freight"')
    )
    grant = case.web.get(case.path + "/authorizations").json()[0]
    assert grant["max_messages"] == 0 and grant["tools"] == ["discover_suppliers"]
    assert case.cmd("start").status_code == 409
    assert case.browser("atlas").get(case.path + "/discovery").status_code == 404
    record_testsuite_property("bearing_profiles", len(results))
    record_testsuite_property(
        "bearing_contact_eligible", sum(r["contact_eligible"] for r in results)
    )


def test_different_material_and_certificate(discovery_case):
    case = discovery_case
    case.owner.execute(
        "UPDATE industrial.purchase_requests SET material_id='pnm',required_certificate='ISO 13485' WHERE organization_id=%s AND id=%s",
        (case.org, case.id),
    )
    rows = discover(case)
    assert [r["supplier_id"] for r in rows] == ["pnm-s"]
    assert (
        rows[0]["technical_status"] == "verify"
        and not rows[0]["evidence"]["certificate"]
    )


def test_scoped_login_and_separate_tool(discovery_case):
    case = discovery_case
    worker = case.worker()
    assert run_once(worker) == "idle"
    view = case.detail()
    assert (
        case.cmd(
            "approve_discovery",
            web=case.browser("demirtas-viewer"),
            snapshot=view["snapshot"],
        ).status_code
        == 403
    )
    assert (
        case.cmd(
            "approve_discovery", snapshot=view["snapshot"], suppliers=["extra"]
        ).status_code
        == 422
    )
    assert case.cmd("approve_discovery", snapshot=view["snapshot"]).status_code == 200
    assert case.cmd("start").status_code == 200
    with connect(worker) as conn:
        job = claim(conn)
        assert job
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT directory_profile FROM industrial.suppliers")
        assert conn.execute(
            "SELECT procurement.perform_tool(%s,%s,%s,'discover_suppliers','internal',ARRAY['material'])",
            job,
        ).fetchone() == ("denied",)
        assert conn.execute(
            "SELECT procurement.execute_job(%s,%s,%s)", job
        ).fetchone() == ("recorded",)


def test_atlas_directory_is_independent(discovery_case):
    case = discovery_case
    case.org = stable_id("atlas")
    case.id = case.campaign(case.org)
    case.path = case.path.rsplit("/", 1)[0] + "/" + case.id
    case.web = case.browser("atlas")
    rows = {r["supplier_id"]: r for r in discover(case)}
    assert (
        rows["s9"]["technical_status"] == "incompatible"
        and not rows["s9"]["contact_eligible"]
    )
    assert rows["mar"]["evidence"]["localOrders"] == 19 and rows["A"]["evidence"][
        "name"
    ].startswith("Atlas")

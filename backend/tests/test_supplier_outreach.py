import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from decimal import ROUND_HALF_UP, Decimal
from threading import Barrier
from time import perf_counter, sleep
from uuid import uuid4

import psycopg
import pytest
from app.industrial.outreach_contracts import OfflineQuoteModel
from app.industrial.seed import stable_id
from app.industrial.worker import claim, execute, run_once
from sqlalchemy.engine import make_url
from test_industrial_postgres import API, import_data, read
from test_orchestration import Case, connect
from test_supplier_discovery import discover

pytestmark = pytest.mark.skipif(
    os.getenv("PUSULA_PG_TESTS") != "1", reason="requires real PostgreSQL"
)


@pytest.fixture
def case(pg, tmp_path):
    with ExitStack() as stack:
        yield Case(pg, stack, tmp_path)


def approve(case, ids, **limits):
    rows = discover(case)
    current = case.detail()
    policy = {
        "suppliers": ids,
        "discoveryRevision": rows[0]["revision"],
        "snapshot": current["snapshot"],
        "maxMessages": len(ids) * 4,
        "maxFollowups": 3,
        "maxTasks": len(ids) * 16,
        "concurrency": 3,
        "fields": ["material", "quantity", "deadline"],
        **limits,
    }
    return case.cmd("approve_outreach", **policy)


def open_campaign(case, ids, **limits):
    assert approve(case, ids, **limits).status_code == 200
    assert case.cmd("start").status_code == 200
    return case.worker()


def drain(dsn, limit=600):
    done = 0
    with connect(dsn) as conn:
        quiet = 0
        for _ in range(limit + 80):
            job = claim(conn)
            if not job:
                quiet += 1
                if quiet >= 4:
                    break
                sleep(0.05)
                continue
            quiet = 0
            assert execute(conn, job, OfflineQuoteModel()) == "recorded"
            done += 1
            if done >= limit:
                break
    return done


def listing(case):
    response = case.web.get(case.path + "/outreach")
    assert response.status_code == 200
    return {v["supplier_id"]: v for v in response.json()}


def test_evidence_and_revisions(case):
    dsn = open_campaign(case, ["A", "B", "C", "D"])
    assert all(
        not row["messages"] and not row["quotes"] for row in listing(case).values()
    )
    drain(dsn)
    rows = listing(case)
    assert case.detail()["status"] == "ready_for_evaluation"
    assert len(rows["D"]["quotes"]) == 2
    assert (
        rows["D"]["quotes"][0]["fields"]["unitPrice"]
        != rows["D"]["quotes"][1]["fields"]["unitPrice"]
    )
    b = rows["B"]
    assert b["quotes"][0]["fields"]["paymentDays"]["status"] == "unknown"
    assert [m["body"] for m in b["messages"] if m["sender"] == "buyer"][
        -1
    ] == "Ödeme vadesi kaç gündür?"
    for sid, field, medium, prefix in (
        ("A", "unitPrice", "image", b"\x89PNG"),
        ("C", "paymentDays", "audio", b"RIFF"),
    ):
        row = rows[sid]
        quote = row["quotes"][-1]
        f = quote["fields"][field]
        assert f["sourceType"] == medium and f["status"] == "reported"
        assert case.web.get(case.path + "/media/" + f["sourceId"]).content.startswith(
            prefix
        )
        assert (
            case.browser("atlas").get(case.path + "/media/" + f["sourceId"]).status_code
            == 404
        )
        assert Decimal(quote["requested_quantity"]) == 4200
        vals = {k: v["value"] for k, v in quote["fields"].items()}
        net = (Decimal(4200) * Decimal(vals["unitPrice"]) * Decimal(".98")).quantize(
            Decimal(".01"), rounding=ROUND_HALF_UP
        )
        taxable = net + Decimal(vals["freight"])
        tax = (taxable * Decimal(".20")).quantize(
            Decimal(".01"), rounding=ROUND_HALF_UP
        )
        assert Decimal(quote["total_try"]) == taxable + tax


def test_bounded_demo_runner_and_human_decision(case):
    dsn = open_campaign(case, ["s12"])
    credential = case.directory / (".env.worker." + make_url(dsn).username)

    def operator(jobs):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.industrial.worker",
                "--credentials",
                str(credential),
                "--max-jobs",
                str(jobs),
                "--poll-seconds",
                "2",
            ],
            capture_output=True,
            check=False,
            timeout=15,
        )
        assert result.returncode == 0

    assert case.web.post(API + "/session/end").status_code == 204
    operator(1)
    case.web = case.browser("demirtas")
    assert len(listing(case)["s12"]["messages"]) == 1
    assert case.cmd("pause").status_code == 200
    operator(1)
    assert len(listing(case)["s12"]["messages"]) == 1
    assert case.cmd("resume").status_code == 200
    operator(3)
    thread = listing(case)["s12"]
    assert thread["review"]["reason"] == "nda"
    key = {"Idempotency-Key": str(uuid4())}
    body = {"resolution": "new_approval", "expectedVersion": case.detail()["version"]}
    endpoint = case.path + "/reviews/" + thread["id"] + "/resolve"
    assert (
        case.browser("demirtas-viewer")
        .post(endpoint, headers=key, json=body)
        .status_code
        == 403
    )
    assert (
        case.browser("atlas").post(endpoint, headers=key, json=body).status_code == 404
    )
    for _ in range(2):
        assert (
            case.web.post(endpoint, headers=key, json=body).json()["status"]
            == "reapproval_required"
        )
    assert listing(case)["s12"]["review"]["resolution"] == "new_approval"


@pytest.mark.parametrize("cause", ["expiry", "erp"])
def test_outreach_revalidates_before_contact(case, cause):
    dsn = open_campaign(case, ["A"])
    with connect(dsn) as conn:
        job = claim(conn)
        if cause == "expiry":
            case.owner.execute(
                """UPDATE procurement.authorizations SET valid_from=now()-interval '3 minutes',
              expires_at=now()-interval '2 minutes' WHERE campaign_id=%s AND policy_version=3""",
                (case.id,),
            )
        else:
            for material in ("sac", "rul"):
                csv = f"type,id,material_id,date,kind,quantity\nmovement,{uuid4().hex},{material},2026-12-04,receipt,1\n".encode()
                assert (
                    import_data(case.web, read(case.web)["revision"], csv).status_code
                    == 200
                )
                assert case.detail()["status"] == (
                    "running" if material == "sac" else "reapproval_required"
                )
        assert (
            execute(conn, job, OfflineQuoteModel()) == "denied"
            and listing(case)["A"]["messages"] == []
        )


def test_directory_change_requires_new_discovery_before_sending(case):
    dsn = open_campaign(case, ["A"])
    discovery_revision = case.web.get(case.path + "/discovery").json()[0]["revision"]
    with connect(dsn) as conn:
        job = claim(conn)
        case.owner.execute(
            """UPDATE industrial.suppliers SET directory_profile=jsonb_set(
            directory_profile,'{syntheticChannel}','false') WHERE organization_id=%s AND id='A'""",
            (case.org,),
        )
        try:
            assert execute(conn, job, OfflineQuoteModel()) == "denied"
            assert case.detail()["status"] == "reapproval_required"
            assert listing(case)["A"]["messages"] == []
            assert (
                case.cmd(
                    "approve_outreach",
                    suppliers=["A"],
                    discoveryRevision=discovery_revision,
                    snapshot=case.detail()["snapshot"],
                    maxMessages=1,
                    maxTasks=4,
                    maxFollowups=0,
                    concurrency=1,
                    fields=["material", "quantity", "deadline"],
                ).status_code
                == 409
            )
        finally:
            case.owner.execute(
                """UPDATE industrial.suppliers SET directory_profile=jsonb_set(
                directory_profile,'{syntheticChannel}','true') WHERE organization_id=%s AND id='A'""",
                (case.org,),
            )


def test_task_budget_and_review_receipt(case):
    dsn = open_campaign(case, ["B"], maxTasks=1)
    assert drain(dsn) == 1
    thread = listing(case)["B"]
    review = thread["review"]
    assert (
        review["reason"] == "task_budget"
        and review["message_id"] == thread["messages"][0]["id"]
    )
    response = case.web.post(
        case.path + "/reviews/" + thread["id"] + "/resolve",
        headers={"Idempotency-Key": str(uuid4())},
        json={"expectedVersion": case.detail()["version"], "resolution": "closed"},
    )
    assert (
        response.status_code == 200
        and listing(case)["B"]["review"]["resolution"] == "closed"
    )


def test_extractor_proposal_must_match_delivered_source(case):
    dsn = open_campaign(case, ["A"])
    assert drain(dsn, 2) == 2
    with connect(dsn) as conn:
        job = claim(conn)
        with pytest.raises(
            psycopg.errors.RaiseException, match="ungrounded_observation"
        ):
            conn.execute(
                "SELECT procurement.outreach_effect(%s,%s,%s,'extract_quote',%s::jsonb)",
                (
                    *job,
                    json.dumps(
                        {
                            "message": str(uuid4()),
                            "signal": "offer",
                            "facts": {"unitPrice": "1.00"},
                        }
                    ),
                ),
            )
        assert not listing(case)["A"]["quotes"]
        assert execute(conn, job, OfflineQuoteModel()) == "recorded"


def test_scope_and_private_mailbox(case):
    assert approve(case, ["mar"]).status_code == 409
    view = case.detail()
    response = case.cmd(
        "approve_outreach",
        suppliers=["A"],
        discoveryRevision=view["revision"],
        snapshot=view["snapshot"],
        maxMessages=1,
        maxFollowups=0,
        maxTasks=6,
        concurrency=1,
        fields=["material", "quantity", "deadline"],
    )
    assert response.status_code == 200
    assert case.cmd("start").status_code == 200
    with connect(case.worker()) as conn:
        for table in (
            "supplier_sim.mailboxes",
            "industrial.messages",
            "industrial.quotations",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("SELECT 1 FROM " + table)
        job = claim(conn)
        assert job
        assert conn.execute(
            "SELECT procurement.outreach_effect(%s,%s,%s,'request_missing_information',NULL)",
            job,
        ).fetchone() == ("denied",)
        assert conn.execute(
            "SELECT procurement.outreach_effect(%s,%s,%s,'send_rfq','{}'::jsonb)", job
        ).fetchone() == ("denied",)
        assert execute(conn, job, OfflineQuoteModel()) == "recorded"
        assert execute(conn, job, OfflineQuoteModel()) == "denied"
    buyer = listing(case)["A"]["messages"]
    assert len(buyer) == 1 and all(
        k not in buyer[0]["body"]
        for k in ["suppliers", "daily", "suggested", "destination", "certificate"]
    )
    assert case.browser("atlas").get(case.path + "/outreach").status_code == 404


def test_handoffs_and_unknown_financials(case):
    ids = [
        "s6",
        "s7",
        "s8",
        "s9",
        "s10",
        "s11",
        "s12",
        "s13",
        "s14",
        "s15",
        "s17",
        "s18",
        "s19",
        "s20",
        "s21",
    ]
    dsn = open_campaign(case, ids)
    drain(dsn)
    rows = listing(case)
    for sid, reason in {
        "s7": "technical_mismatch",
        "s8": "technical_mismatch",
        "s9": "late_delivery",
        "s12": "nda",
        "s13": "commitment",
        "s14": "financial_conflict",
        "s15": "unsafe",
        "s17": "critical_info_missing",
        "s18": "currency_review",
        "s19": "technical_uncertainty",
        "s20": "restricted_terms",
        "s21": "request_competitor",
    }.items():
        assert (
            rows[sid]["review"]["reason"] == reason
            and rows[sid]["review"]["message_id"]
        )
    assert rows["s17"]["quotes"][-1]["fields"]["freight"]["status"] == "unknown"
    assert [
        m["body"] for m in rows["s17"]["messages"]
        if m["sender"] == "buyer" and "Nakliye bedeli nedir?" in m["body"]
    ] == ["Nakliye bedeli nedir?"]
    assert rows["s14"]["quotes"][-1]["fields"]["unitPrice"]["status"] == "conflicting"
    assert rows["s18"]["quotes"][-1]["total_try"] is None
    assert rows["s11"]["status"] == "no_response" and not rows["s11"]["quotes"]
    assert [m["sender"] for m in rows["s11"]["messages"]] == ["buyer"]
    assert rows["s6"]["status"] == "not_eligible"
    assert len(rows["s21"]["messages"]) == 2 and not rows["s21"]["quotes"]
    assert any("Garanti" in m["body"] for m in rows["s10"]["messages"])
    assert case.detail()["status"] == "ready_for_evaluation"


def test_budget_lease_race_and_recovery(case):
    dsn = open_campaign(case, ["B"], maxMessages=1, maxTasks=8, concurrency=1)
    other = case.worker()
    gate = Barrier(2)

    def compete(d):
        with connect(d) as conn:
            gate.wait(timeout=8)
            return claim(conn)

    with ThreadPoolExecutor(2) as pool:
        leases = list(pool.map(compete, [dsn, other]))
    assert sum(bool(v) for v in leases) == 1
    idx = next(i for i, j in enumerate(leases) if j)
    case.expire_lease()
    with connect([dsn, other][1 - idx]) as fresh, connect([dsn, other][idx]) as stale:
        new = claim(fresh)
        assert new[0] == leases[idx][0]
        assert execute(stale, leases[idx], OfflineQuoteModel()) == "denied"
        assert execute(fresh, new, OfflineQuoteModel()) == "recorded"
    drain(dsn)
    row = listing(case)["B"]
    assert (
        len([m for m in row["messages"] if m["sender"] == "buyer"]) == 1
        and row["review"]["reason"] == "message_budget"
    )


def test_outreach_cancel_race(case):
    dsn = open_campaign(case, ["A"])
    with connect(dsn) as conn:
        job = claim(conn)
    gate = Barrier(2)

    def send():
        with connect(dsn) as conn:
            gate.wait(timeout=8)
            return execute(conn, job, OfflineQuoteModel())

    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(send)
        gate.wait(timeout=8)
        assert case.cmd("cancel").status_code == 200
        delivered = result.result(timeout=10) == "recorded"
    row = listing(case)["A"]
    assert row["status"] == "cancelled" and len(row["messages"]) == int(delivered)
    assert run_once(dsn) == "idle"


def test_thirty_suppliers_and_independent_tenants(case, record_testsuite_property):
    ids = [r["supplier_id"] for r in discover(case) if r["contact_eligible"]]
    assert len(ids) == 30
    view = case.detail()
    allowed = case.cmd(
        "approve_outreach",
        suppliers=ids,
        discoveryRevision=view["revision"],
        snapshot=view["snapshot"],
        maxMessages=120,
        maxFollowups=3,
        maxTasks=480,
        concurrency=3,
        fields=["material", "quantity", "deadline"],
    )
    assert allowed.status_code == 200 and case.cmd("start").status_code == 200
    other = Case(case.db, case.stack, case.directory)
    other.org = stable_id("atlas")
    other.id = other.campaign(other.org)
    other.path = case.path.rsplit("/", 1)[0] + "/" + other.id
    other.web = other.browser("atlas")
    atlas = open_campaign(other, ["A"])
    workers = [case.worker() for _ in range(4)]
    with ExitStack() as group:
        conns = [group.enter_context(connect(d)) for d in workers]
        leased = [claim(conn) for conn in conns]
        assert [bool(j) for j in leased] == [True, True, True, False]
        for c, j in zip(conns, leased, strict=True):
            if j:
                assert execute(c, j, OfflineQuoteModel()) == "recorded"
    start = perf_counter()
    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(drain, [*workers[:3], atlas]))
    elapsed = perf_counter() - start
    rows = listing(case)
    assert len(rows) == 30 and all(
        v["status"]
        in {"quote_ready", "not_eligible", "no_response", "human_review_required"}
        for v in rows.values()
    )
    assert (
        len(listing(other)) == 1
        and case.web.get(other.path + "/outreach").status_code == 404
    )
    assert case.detail()["status"] == other.detail()["status"] == "ready_for_evaluation"
    first_page = case.web.get(case.path + "/tasks").json()
    assert len(first_page) == 50
    second_page = case.web.get(
        case.path + "/tasks",
        params={"before": first_page[-1]["revision"], "beforeId": first_page[-1]["id"]},
    ).json()
    assert len(second_page) == 50 and {t["id"] for t in first_page}.isdisjoint(
        t["id"] for t in second_page
    )
    report = {
        "elapsedSeconds": round(elapsed, 3),
        "completedTasks": sum(done[:3]) + 3,
        "suppliers": len(rows),
        "messages": sum(len(v["messages"]) for v in rows.values()),
        "replies": sum(
            any(m["sender"] == "supplier" for m in v["messages"]) for v in rows.values()
        ),
        "reviews": sum(bool(v["review"]) for v in rows.values()),
        "ready": sum(v["status"] == "quote_ready" for v in rows.values()),
        "partial": rows["s5"]["reason"],
        "exampleMessages": [m["body"] for m in rows["B"]["messages"]],
        "exampleEvidence": rows["C"]["quotes"][0]["fields"]["paymentDays"],
        "exampleOffer": {
            "quantity": rows["A"]["quotes"][0]["requested_quantity"],
            "totalTRY": rows["A"]["quotes"][0]["total_try"],
            "unitPrice": rows["A"]["quotes"][0]["fields"]["unitPrice"],
        },
        "handoffExamples": {
            key: rows[key]["review"] for key in ("s12", "s13", "s14", "s15")
        },
        "statusCounts": {
            status: sum(row["status"] == status for row in rows.values())
            for status in sorted({row["status"] for row in rows.values()})
        },
    }
    record_testsuite_property(
        "offline_campaign", json.dumps(report, ensure_ascii=False)
    )

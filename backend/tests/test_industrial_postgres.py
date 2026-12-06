import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from app.config import Settings
from app.industrial.local import (
    ENV_FILE,
    LocalEnvironment,
    database_url,
    migrate,
    passwords,
)
from app.industrial.seed import seed, stable_id
from app.industrial.store import SESSION_COOKIE, identity
from app.main import create_app
from fastapi.testclient import TestClient
from foundation_database import temporary_database
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from test_erp_import import xlsx

pytestmark = pytest.mark.skipif(
    os.getenv("PUSULA_PG_TESTS") != "1", reason="enable with PUSULA_PG_TESTS=1"
)
API = "/api/v2/industrial"
ROOT = Path(__file__).resolve().parents[2]


def test_local_configuration_repr_omits_credentials():
    fixture = (LocalEnvironment(password="synthetic-test-marker"), "disposable-db")
    assert "synthetic-test-marker" not in repr(fixture)


def external_network_forbidden(_: httpx.Request) -> httpx.Response:
    pytest.fail("Industrial or fake provider attempted external HTTP")


@contextmanager
def client(pg, *, peer="testclient", **options):
    config, identifier, _ = pg
    settings = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        model_provider="fake",
        industrial_database_url=database_url(config, db=identifier),
        industrial_demo_auth=True,
        **options,
    )
    app = create_app(
        settings, transport=httpx.MockTransport(external_network_forbidden)
    )
    with TestClient(app, client=(peer, 50000)) as connection:
        yield connection


def login(connection, pg, username):
    password = passwords(pg[0])[username]
    response = connection.post(
        API + "/session", json={"username": username, "password": password}
    )
    assert response.status_code == 204
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=strict" in response.headers["set-cookie"].lower()
    assert "no-store" in response.headers["cache-control"]
    return connection


def read(connection):
    response = connection.get(API + "/workspace")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()["workspace"]


def sync(connection, revision, key=None):
    return connection.post(
        API + "/commands",
        headers={"Idempotency-Key": key or str(uuid4())},
        json={"expectedRevision": revision, "command": {"type": "sync"}},
    )


def import_data(connection, revision, content, format="csv", key=None):
    return connection.post(
        API + "/erp/import",
        params={"format": format, "expectedRevision": revision},
        content=content,
        headers={
            "Content-Type": "application/octet-stream",
            "Idempotency-Key": key or str(uuid4()),
        },
    )


def test_migration_twice_and_seed_is_repeatable(pg):
    config, identifier, changes = pg
    assert {k: v["movements"] for k, v in changes.items()} == {
        "demirtas": 632,
        "atlas": 632,
    }
    assert {v["campaignSuppliers"] for v in changes.values()} == {30}
    url = database_url(config, owner=True, db=identifier)
    migrate(url)
    assert all(not status["seeded"] for status in seed(url, passwords(config)).values())
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            assert (
                conn.scalar(text("SELECT version_num FROM alembic_version"))
                == ScriptDirectory.from_config(Config(str(ROOT / "backend" / "alembic.ini"))).get_current_head()
            )
            assert (
                conn.scalar(text("SELECT count(*) FROM industrial.stock_movements"))
                >= 1264
            )
            assert (
                conn.scalar(text("SELECT count(*) FROM industrial.organizations")) == 2
            )
        with pytest.raises(RuntimeError, match="Downgrade is restricted"):
            migrate(url, "downgrade", "base")
    finally:
        engine.dispose()


def test_empty_database_downgrade_and_reupgrade(pg):
    config, _, _ = pg
    with temporary_database(config) as identifier:
        url = database_url(config, owner=True, db=identifier)
        migrate(url)
        migrate(url, "downgrade", "0004_supplier_discovery")
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                assert conn.scalar(text("SELECT to_regnamespace('supplier_sim')")) is None
                assert not conn.scalar(text("""
                    SELECT has_column_privilege('pusula_dispatch','industrial.conversations','status','UPDATE')
                """))
            migrate(url, "downgrade", "base")
            with engine.connect() as conn:
                assert conn.scalar(text("SELECT to_regnamespace('industrial')")) is None
            migrate(url)
            with engine.connect() as conn:
                assert (
                    conn.scalar(text("SELECT count(*) FROM industrial.stock_forecasts"))
                    == 0
                )
        finally:
            engine.dispose()


def test_organization_is_selected_by_session_and_roles(pg):
    with client(pg) as a, client(pg) as b, client(pg) as viewer:
        assert a.get(API + "/workspace").status_code == 401
        assert (
            a.post(
                API + "/session",
                json={"username": "demirtas", "password": "invalid-password"},
            ).status_code
            == 401
        )
        assert (
            a.post(
                API + "/session",
                json={
                    "username": "demirtas",
                    "password": "invalid-password",
                    "organization_id": str(stable_id("atlas")),
                },
            ).status_code
            == 422
        )
        login(a, pg, "demirtas")
        login(b, pg, "atlas")
        login(viewer, pg, "demirtas-viewer")
        a_data, b_data = read(a), read(b)
        assert a_data["company"]["name"] != b_data["company"]["name"]
        assert {"FTR-2026-2291"} == {row["id"] for row in a_data["documents"]}
        assert {"ATLAS-DOC-001"} == {row["id"] for row in b_data["documents"]}
        assert a_data["purchases"] != b_data["purchases"]
        assert a_data["suppliers"] != b_data["suppliers"]
        assert (
            a.get(
                API + "/workspace", params={"organization_id": str(stable_id("atlas"))}
            ).json()["workspace"]
            == a_data
        )
        assert (
            a.get(API + "/materials/MK-1042").json()["stock"]["onHand"]
            == a_data["materials"][0]["stock"]["onHand"]
        )
        assert not read(viewer)["foundation"]["canSync"]
        assert sync(viewer, a_data["revision"]).status_code == 403
        denied = a.post(
            API + "/commands",
            headers={
                "Idempotency-Key": str(uuid4()),
                "Origin": "https://other.invalid",
            },
            json={"expectedRevision": a_data["revision"], "command": {"type": "sync"}},
        )
        assert denied.status_code == 403
        assert (
            a.post(
                API + "/commands",
                headers={"Idempotency-Key": str(uuid4())},
                json={
                    "expectedRevision": a_data["revision"],
                    "command": {"type": "authorize"},
                },
            ).status_code
            == 501
        )
        token = a.cookies.get(SESSION_COOKIE)
        assert a.post(API + "/session/end").status_code == 204
        a.cookies.set(SESSION_COOKIE, token)
        assert a.get(API + "/workspace").status_code == 401


def test_login_rotation_revokes_previous_cookie(pg):
    with client(pg, peer="192.0.2.61") as browser, client(pg) as previous:
        login(browser, pg, "demirtas")
        previous.cookies.set(SESSION_COOKIE, browser.cookies.get(SESSION_COOKIE))
        login(browser, pg, "atlas")
        assert previous.get(API + "/workspace").status_code == 401
        assert read(browser)["documents"][0]["id"] == "ATLAS-DOC-001"


def test_rls_filters_direct_reads_joins_and_mutations(pg):
    config, identifier, _ = pg
    other = stable_id("atlas")
    own = stable_id("demirtas")
    with client(pg) as a, client(pg) as viewer:
        login(a, pg, "demirtas")
        login(viewer, pg, "demirtas-viewer")
        from app.industrial.store import digest

        engine = create_engine(
            database_url(config, db=identifier), pool_size=1, max_overflow=0
        )
        try:
            with engine.begin() as conn:
                assert (
                    conn.scalar(text("SELECT count(*) FROM industrial.inventory")) == 0
                )
                assert conn.scalar(
                    text("""
                    SELECT NOT rolsuper AND NOT rolbypassrls
                    FROM pg_roles WHERE rolname = current_user
                """)
                )
                identity(conn, digest(a.cookies.get(SESSION_COOKIE)))
                for name in (
                    "inventory",
                    "documents",
                    "supplier_performance",
                    "purchase_records",
                    "recommendations",
                ):
                    assert set(
                        conn.scalars(
                            text(
                                f"SELECT DISTINCT organization_id FROM industrial.{name}"
                            )
                        )
                    ) == {own}
                assert (
                    conn.execute(
                        text(
                            "UPDATE industrial.inventory SET on_hand=1 WHERE organization_id=:org"
                        ),
                        {"org": other},
                    ).rowcount
                    == 0
                )
                with pytest.raises(DBAPIError) as error, conn.begin_nested():
                    conn.execute(
                        text("""
                        INSERT INTO industrial.inventory (organization_id,id,as_of,on_hand,reserved,source,synced_at)
                        VALUES (:org, 'rul', '2026-12-05', 1, 0, 'synthetic', now())
                    """),
                        {"org": other},
                    )
                assert error.value.orig.sqlstate == "42501"
                assert not conn.scalar(
                    text(
                        "SELECT has_table_privilege(current_user, 'industrial.sessions', 'SELECT')"
                    )
                )
            with engine.begin() as conn:
                assert (
                    conn.scalar(text("SELECT count(*) FROM industrial.inventory")) == 0
                )
                identity(conn, digest(viewer.cookies.get(SESSION_COOKIE)))
                assert (
                    conn.execute(
                        text("UPDATE industrial.inventory SET on_hand=on_hand")
                    ).rowcount
                    == 0
                )
        finally:
            engine.dispose()


def test_transactions_dedupe_cross_tenant_and_restarted_app(pg):
    csv = b"type,id,as_of,on_hand,reserved\nstock,rul,2026-12-05,2000,0\n"
    with client(pg) as a, client(pg) as b:
        login(a, pg, "demirtas")
        login(b, pg, "atlas")
        second_before = read(b)
        initial = read(a)
        key = str(uuid4())
        result = sync(a, initial["revision"], key)
        assert result.status_code == 200, result.text
        after = result.json()["workspace"]
        assert len(after["movements"]) == len(initial["movements"])
        assert (
            after["foundation"]["recommendations"]
            == initial["foundation"]["recommendations"]
        )
        assert (
            sync(a, initial["revision"], key).json()["workspace"]["revision"]
            == after["revision"]
        )
        assert sync(a, initial["revision"]).status_code == 409
        assert import_data(a, after["revision"], csv, key=key).status_code == 409
        updated = import_data(a, after["revision"], csv)
        assert updated.status_code == 200, updated.text
        current = updated.json()["workspace"]
        assert current["materials"][0]["stock"]["onHand"] == 2000
        assert current["materials"][0]["forecast"]["coverDays"] == 15
        assert (
            current["foundation"]["recommendations"]
            != initial["foundation"]["recommendations"]
        )
        assert read(b) == second_before
        assert (
            sync(a, current["revision"]).json()["workspace"]["materials"][0]["stock"][
                "onHand"
            ]
            == 2000
        )
    with client(pg) as restarted:
        login(restarted, pg, "demirtas")
        assert read(restarted)["materials"][0]["stock"]["onHand"] == 2000


def test_excel_import_and_invalid_batch_do_not_corrupt_ledger(pg):
    with client(pg) as a:
        login(a, pg, "atlas")
        w = read(a)
        columns = ["type", "id", "material_id", "date", "kind", "quantity"]
        payload = xlsx(
            columns,
            ["movement", "EXCEL-MOVE-1", "rul", "2026-12-04", "consumption", -40],
        )
        accepted = import_data(a, w["revision"], payload, "xlsx")
        assert accepted.status_code == 200, accepted.text
        after = accepted.json()["workspace"]
        assert len(after["movements"]) == len(w["movements"]) + 1
        again = import_data(a, after["revision"], payload, "xlsx").json()["workspace"]
        assert len(again["movements"]) == len(after["movements"])
        assert not any(
            again["foundation"]["connections"][1]["report"]["changes"].values()
        )

        inconsistent = (
            b"type,id,as_of,on_hand,material_id,date,kind,quantity\n"
            b"stock,rul,2026-12-05,1,,,,\n"
            b"movement,EXCEL-MOVE-1,,,rul,2026-12-04,consumption,-41\n"
        )
        invalid = import_data(a, again["revision"], inconsistent)
        assert invalid.status_code == 422
        assert (
            invalid.json()["detail"]["issues"][0]["code"] == "conflicting_movement_id"
        )
        assert (
            read(a)["materials"][0]["stock"]["onHand"]
            == again["materials"][0]["stock"]["onHand"]
        )
        bad_plan = b"type,id,material_id,date,quantity,order_id\narrival,extra,sac,2026-12-09,50,PO-SAC-09\n"
        rejected = import_data(a, read(a)["revision"], bad_plan)
        assert (
            rejected.status_code == 422
            and rejected.json()["detail"]["issues"][0]["code"]
            == "arrivals_exceed_open_order"
        )
        assert a.get(API + "/erp/status").json()[1]["status"] == "error"
        format_error = import_data(a, read(a)["revision"], b"fake zip", "xlsx")
        assert format_error.status_code == 422
        assert (
            import_data(a, read(a)["revision"], b"q" * (1024 * 1024 + 1)).status_code
            == 413
        )


def test_database_rate_limit_across_app_instances(pg):
    with (
        client(pg, industrial_login_rate=1) as a,
        client(pg, industrial_login_rate=1) as b,
    ):
        request = {"username": "atlas", "password": "incorrect-password"}
        # The module shares this database. Use a separate TestClient address for this limiter scenario.
        with TestClient(a.app, client=("192.0.2.60", 50000)) as first:
            assert first.post(API + "/session", json=request).status_code == 401
        with TestClient(b.app, client=("192.0.2.60", 50000)) as second:
            response = second.post(API + "/session", json=request)
            assert (
                response.status_code == 429 and response.headers["retry-after"] == "60"
            )


@pytest.mark.skipif(
    os.getenv("PUSULA_PG_BACKUP_TEST") != "1",
    reason="requires Compose pg_dump and pg_restore",
)
def test_logical_backup_and_restore_with_rls(pg):
    config, identifier, _ = pg
    compose = [
        "docker",
        "compose",
        "--env-file",
        str(ENV_FILE),
        "exec",
        "-T",
        "postgres",
    ]
    dump = subprocess.run(
        compose
        + [
            "pg_dump",
            "-U",
            "pusula_owner",
            "-Fc",
            "-d",
            identifier,
            "--exclude-table-data=industrial.sessions",
            "--exclude-table-data=industrial.rate_limits",
        ],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout
    assert dump.startswith(b"PGDMP")
    with temporary_database(config) as restored:
        subprocess.run(
            compose + ["pg_restore", "-U", "pusula_owner", "-e", "-d", restored],
            cwd=ROOT,
            input=dump,
            capture_output=True,
            check=True,
        )
        with client((config, restored, {})) as a, client((config, restored, {})) as b:
            login(a, pg, "demirtas")
            login(b, pg, "atlas")
            assert read(a)["rfq"]["quantity"] == 4200
            assert read(b)["documents"][0]["id"] == "ATLAS-DOC-001"
            assert "ATLAS-DOC-001" not in json.dumps(read(a))

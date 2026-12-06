import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from app.industrial.local import database_url
from app.industrial.provision_worker import provision
from app.industrial.seed import stable_id
from app.industrial.worker import claim, perform, run_once
from dotenv import dotenv_values
from psycopg import sql
from sqlalchemy.engine import make_url
from test_industrial_postgres import API, client, login

pytestmark = pytest.mark.skipif(
    os.getenv("PUSULA_PG_TESTS") != "1", reason="requires real PostgreSQL"
)


class Case:
    def __init__(self, db, stack: ExitStack, directory: Path):
        self.db = db
        self.directory = directory
        self.stack = stack
        self.target = make_url(database_url(db[0], owner=True, db=db[1])).set(
            drivername="postgresql"
        )
        self.owner = stack.enter_context(
            psycopg.connect(
                self.target.render_as_string(hide_password=False), autocommit=True
            )
        )
        self.org = stable_id("demirtas")
        self.id = self.campaign(self.org)
        self.path = API + "/campaigns/" + self.id
        self.web = self.browser("demirtas")

    def browser(self, user):
        web = self.stack.enter_context(
            client(self.db, peer=uuid4().hex, industrial_write_rate=200)
        )
        return login(web, self.db, user)

    def campaign(self, org):
        cid = "test-" + uuid4().hex
        with self.owner.transaction():
            self.owner.execute(
                """INSERT INTO industrial.purchase_requests
                SELECT organization_id,%s,material_id,quantity,deadline,destination,required_certificate,created_at
                FROM industrial.purchase_requests WHERE organization_id=%s ORDER BY created_at,id LIMIT 1""",
                (cid, org),
            )
            self.owner.execute(
                """INSERT INTO industrial.rfq_campaigns(organization_id,id,request_id,status,created_at)
                VALUES(%s,%s,%s,'awaiting_approval',now())""",
                (org, cid, cid),
            )
        return cid

    def worker(self, org=None, campaign=None):
        path = provision(
            self.owner,
            org or self.org,
            campaign or self.id,
            self.target,
            self.directory,
        )
        principal = path.name.removeprefix(".env.worker.")

        def cleanup():
            self.owner.execute(
                sql.SQL("DROP ROLE {}").format(sql.Identifier(principal))
            )
            path.unlink()

        self.stack.callback(cleanup)
        return dotenv_values(path)["PROCUREMENT_WORKER_DSN"]

    def detail(self):
        response = self.web.get(self.path)
        assert response.status_code == 200
        return response.json()

    def cmd(self, action, *, web=None, key=None, view=None, **values):
        view = view or self.detail()
        body = {"action": action, **values}
        if action == "approve":
            body = {
                "snapshot": view["snapshot"],
                "maxTasks": 1,
                "expiresAt": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                **body,
            }
        return (web or self.web).post(
            self.path + "/commands",
            headers={"Idempotency-Key": str(key or uuid4())},
            json={"expectedVersion": view["version"], "command": body},
        )

    def running(self):
        assert self.cmd("approve").status_code == 200
        assert self.cmd("start").status_code == 200

    def expire_lease(self):
        self.owner.execute(
            "UPDATE procurement.tasks SET lease_until=now()-interval '1 second' WHERE campaign_id=%s AND state='leased'",
            (self.id,),
        )

    def effects(self):
        return self.owner.execute(
            """SELECT count(*) FROM industrial.command_receipts WHERE organization_id=%s
            AND id IN (SELECT 'effect:'||id FROM procurement.tasks WHERE campaign_id=%s)""",
            (self.org, self.id),
        ).fetchone()[0]


@pytest.fixture
def case(pg, tmp_path):
    with ExitStack() as stack:
        yield Case(pg, stack, tmp_path)


@contextmanager
def connect(dsn):
    with psycopg.connect(dsn, autocommit=True) as conn:
        yield conn


def test_unapproved_and_viewer_cannot_start(case):
    assert case.cmd("start").status_code == 409
    assert run_once(case.worker()) == "idle"
    assert case.cmd("approve", web=case.browser("demirtas-viewer")).status_code == 403
    assert (
        case.cmd("approve", expiresAt=datetime.now(UTC).isoformat()).status_code == 409
    )
    assert case.cmd("approve", maxTasks=2).status_code == 422


def test_snapshot_and_command_replay(case):
    view = case.detail()
    assert view["parameters"]["suggested"] == "4100.000000"
    assert int(float(view["parameters"]["quantity"])) == 4200
    assert case.cmd("approve", snapshot="0" * 64).status_code == 409
    key = uuid4()
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    for _ in range(2):
        assert (
            case.cmd("approve", key=key, view=view, expiresAt=expires).status_code
            == 200
        )
    assert case.cmd("cancel", key=key, view=view).status_code == 409
    assert case.owner.execute(
        "SELECT count(*) FROM procurement.tasks WHERE campaign_id=%s", (case.id,)
    ).fetchone() == (1,)


def test_worker_continues_after_logout_and_records_once(case):
    case.running()
    worker = case.worker()
    assert case.web.post(API + "/session/end").status_code == 204
    with connect(worker) as conn:
        job = claim(conn)
        assert job
        assert perform(conn, *job) == "recorded"
        assert perform(conn, *job) == "already_recorded"
    assert run_once(worker) == "idle" and case.effects() == 1


def test_committed_erp_import_requires_reapproval_and_rejected_batch_preserves_grant(case):
    from test_industrial_postgres import import_data, read

    case.running()
    revision = read(case.web)["revision"]
    header = b"type,id,material_id,date,kind,quantity\n"
    invalid = header + b"movement,WP09-IN,rul,2026-12-04,receipt,-1\n"
    assert import_data(case.web,revision,invalid).status_code == 422
    assert case.detail()["status"] == "running"
    valid = header + b"movement,WP09-IN,rul,2026-12-04,receipt,32\n"
    assert import_data(case.web,read(case.web)["revision"],valid).status_code == 200
    assert case.detail()["status"] == "reapproval_required"
    assert run_once(case.worker()) == "idle"


def test_worker_scope_and_gateway(case):
    case.running()
    worker = case.worker()
    with connect(worker) as conn:
        job = claim(conn)
        assert job
        assert conn.execute(
            "SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication) FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (True,)
        assert conn.execute(
            "SELECT count(*) FROM pg_class WHERE relowner=current_user::regrole"
        ).fetchone() == (0,)
        for table in (
            "industrial.inventory",
            "procurement.tasks",
            "procurement.worker_assignments",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(
                    sql.SQL("SELECT 1 FROM {}").format(
                        sql.Identifier(*table.split("."))
                    )
                )
        for tool, channel, fields in (
            ("send.order", "internal", ["quantity"]),
            ("synthetic.review", "email", ["material"]),
            ("synthetic.review", "internal", ["supplier_price"]),
        ):
            assert conn.execute(
                "SELECT procurement.perform_tool(%s,%s,%s,%s,%s,%s)",
                (*job, tool, channel, fields),
            ).fetchone() == ("denied",)
        for org in (case.org, stable_id("atlas")):
            other = case.worker(org, case.campaign(org))
            with connect(other) as second:
                assert claim(second) is None and perform(second, *job) == "denied"
        assert case.effects() == 0


def test_concurrent_claim_and_crash_recovery(case):
    case.running()
    workers = [case.worker(), case.worker()]
    gate = Barrier(2)

    def compete(dsn):
        with connect(dsn) as conn:
            gate.wait(timeout=10)
            return claim(conn)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(compete, workers))
    winner = next(i for i, job in enumerate(results) if job)
    assert sum(bool(job) for job in results) == 1
    case.expire_lease()
    with connect(workers[1 - winner]) as fresh, connect(workers[winner]) as old:
        recovered = claim(fresh)
        assert recovered[0] == results[winner][0] and recovered[1] != results[winner][1]
        assert perform(old, *results[winner]) == "denied"
        assert perform(fresh, *recovered) == "recorded"
    assert case.effects() == 1


def test_attempt_limit_and_explicit_restart(case):
    case.running()
    with connect(case.worker()) as conn:
        for _ in range(3):
            assert claim(conn)
            case.expire_lease()
        assert claim(conn) is None
        assert case.detail()["status"] == "failed"
        assert case.cmd("resume").status_code == 409
        assert case.cmd("revoke").status_code == 200
        case.running()
        assert perform(conn, *claim(conn)) == "recorded"


@pytest.mark.parametrize(
    "change", ["expiry", "cancel", "revoke", "membership", "user", "worker"]
)
def test_revocation_before_effect(case, change):
    case.running()
    with connect(case.worker()) as conn:
        job = claim(conn)
        if change in ("cancel", "revoke"):
            assert case.cmd(change).status_code == 200
        elif change == "expiry":
            case.owner.execute(
                """UPDATE procurement.authorizations SET valid_from=now()-interval '2 minutes',
                expires_at=now()-interval '1 minute' WHERE campaign_id=%s""",
                (case.id,),
            )
        elif change == "worker":
            case.owner.execute(
                "UPDATE procurement.worker_assignments SET active=false WHERE campaign_id=%s",
                (case.id,),
            )
        else:
            if change == "membership":
                for role in ("viewer", "planner"):
                    case.owner.execute(
                        "UPDATE industrial.memberships SET role=%s WHERE user_id=%s",
                        (role, stable_id("demirtas:user")),
                    )
            else:
                for active in (False, True):
                    case.owner.execute(
                        "UPDATE industrial.users SET active=%s WHERE id=%s",
                        (active, stable_id("demirtas:user")),
                    )
        assert perform(conn, *job) == "denied"
        assert claim(conn) is None and case.effects() == 0


def test_pause_and_resume_invalidates_lease(case):
    case.running()
    with connect(case.worker()) as conn:
        old = claim(conn)
        assert case.cmd("pause").json()["status"] == "paused"
        assert case.cmd("resume").json()["status"] == "running"
        assert perform(conn, *old) == "denied"
        assert perform(conn, *claim(conn)) == "recorded"
        assert case.cmd("complete").json()["status"] == "completed"


def test_amend_requires_new_snapshot_and_preserves_approval(case):
    case.running()
    changed = case.cmd(
        "amend", quantity="4300", certificate="ISO 9001", deadline="2027-01-15"
    ).json()
    assert changed["status"] == "reapproval_required"
    assert case.owner.execute(
        "SELECT (parameters->>'quantity')::numeric,revoked_at IS NOT NULL FROM procurement.authorizations WHERE campaign_id=%s",
        (case.id,),
    ).fetchone() == (4200, True)
    assert case.cmd("start").status_code == 409
    case.running()
    assert case.detail()["revision"] > changed["revision"]


@pytest.mark.parametrize(
    "source", ["receipt", "open_order", "production", "forecast", "specification"]
)
def test_material_specific_invalidation(case, source):
    case.running()
    material = case.detail()["parameters"]["material"]
    if source == "receipt":
        for key in ("sac", material):
            case.owner.execute(
                """INSERT INTO industrial.stock_movements VALUES(%s,%s,%s,current_date,'receipt',1,'synthetic',now())""",
                (case.org, uuid4().hex, key),
            )
            if key != material:
                assert case.detail()["status"] == "running"
    elif source == "open_order":
        case.owner.execute(
            "INSERT INTO industrial.open_purchase_orders VALUES(%s,%s,%s,1,current_date,'synthetic',now())",
            (case.org, uuid4().hex, material),
        )
    elif source == "production":
        case.owner.execute(
            "INSERT INTO industrial.production_requirements VALUES(%s,%s,%s,current_date,1,0,'incremental','synthetic',now())",
            (case.org, uuid4().hex, material),
        )
    elif source == "forecast":
        for factor in (1.01, 1.2):
            case.owner.execute(
                """UPDATE industrial.stock_forecasts SET result=jsonb_set(result,'{daily}',to_jsonb((result->>'daily')::numeric * %s))
            WHERE organization_id=%s AND id=%s""",
                (factor, case.org, material),
            )
            if factor == 1.01:
                assert case.detail()["status"] == "running"
    else:
        case.owner.execute(
            "UPDATE industrial.materials SET specification=specification||' v2' WHERE organization_id=%s AND id=%s",
            (case.org, material),
        )
    assert case.detail()["status"] == "reapproval_required"
    assert run_once(case.worker()) == "idle"


def test_sse_replay_isolated_and_secret_free(case):
    case.running()

    def stream(headers=None):
        result = case.web.get(case.path + "/events", headers=headers or {})
        assert result.status_code == 200 and result.headers["content-type"].startswith(
            "text/event-stream"
        )
        return [
            json.loads(line[6:])
            for line in result.text.splitlines()
            if line.startswith("data: ")
        ]

    before = stream()
    cursor = before[-1]["id"]
    assert case.cmd("pause").status_code == 200
    after = stream({"Last-Event-ID": str(cursor)})
    assert after and all(e["id"] > cursor for e in after)
    assert stream() == before + after
    assert case.browser("atlas").get(case.path + "/events").status_code == 404
    assert (
        case.web.get(
            case.path + "/events", headers={"Last-Event-ID": "invalid"}
        ).status_code
        == 422
    )
    safe = json.dumps(before + after)
    assert all(v not in safe for k, v in case.db[0].items() if "PASSWORD" in k)
    assert all(e["source"] and e["version"] > 0 for e in after)


def test_cancel_races_with_effect(case):
    case.running()
    worker = case.worker()
    with connect(worker) as conn:
        job = claim(conn)
    gate = Barrier(2)

    def effect():
        with connect(worker) as conn:
            gate.wait(timeout=10)
            return perform(conn, *job)

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(effect)
        gate.wait(timeout=10)
        result = case.cmd("cancel")
        if result.status_code == 409:
            result = case.cmd("cancel")
        assert result.status_code == 200
        outcome = future.result(timeout=10)
    rows = case.owner.execute(
        "SELECT kind FROM procurement.events WHERE campaign_id=%s ORDER BY id",
        (case.id,),
    ).fetchall()
    assert rows[-1] == ("campaign.cancelled",)
    assert case.effects() == int(outcome == "recorded")
    with connect(worker) as conn:
        assert perform(conn, *job) == "denied"


def test_authority_history_and_technical_logs(case, caplog):
    from app.industrial.store import SESSION_COOKIE

    view = case.detail()
    case.running()
    dsn = case.worker()
    session_token = case.web.cookies.get(SESSION_COOKIE)
    with connect(dsn) as worker:
        job = claim(worker)
        assert job and perform(worker, *job) == "recorded"
    history = case.web.get(case.path + "/authorizations").json()
    assert len(history) == 1
    grant = history[0]
    assert grant["parameters"] == view["parameters"]
    assert (grant["max_tasks"], grant["max_messages"]) == (1, 0)
    assert grant["tools"] == ["synthetic.review"] and grant["channels"] == ["internal"]
    tasks = case.web.get(case.path + "/tasks").json()
    assert [t["state"] for t in tasks] == ["succeeded"] and not any(
        "lease" in t for t in tasks
    )
    assert case.browser("atlas").get(case.path + "/tasks").status_code == 404
    assert case.browser("atlas").get(case.path + "/authorizations").status_code == 404
    log = (
        json.dumps(
            case.owner.execute(
                "SELECT summary FROM industrial.audit_logs WHERE organization_id=%s AND summary->>'campaign'=%s",
                (case.org, case.id),
            ).fetchall()
        )
        + caplog.text
    )
    if any(
        value in log
        for value in [
            str(job[1]),
            make_url(dsn).password,
            session_token,
            *[v for k, v in case.db[0].items() if "PASSWORD" in k],
        ]
    ):
        pytest.fail("Sensitive value detected in technical audit or application logs")


def test_shared_industrial_api_rejects_paid_provider(case):
    from app.config import Settings
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        model_provider="openrouter",
        industrial_database_url=database_url(case.db[0], db=case.db[1]),
    )
    with pytest.raises(ValueError, match="offline provider"):
        create_app(settings)


def test_synthetic_gateway_latency(case, record_testsuite_property):
    from statistics import median
    from time import perf_counter

    measurements = {"claim": [], "effect": []}
    for _ in range(10):
        case.id = case.campaign(case.org)
        case.path = API + "/campaigns/" + case.id
        case.running()
        with connect(case.worker()) as conn:
            start = perf_counter()
            job = claim(conn)
            middle = perf_counter()
            assert job and perform(conn, *job) == "recorded"
            end = perf_counter()
        measurements["claim"].append((middle - start) * 1000)
        measurements["effect"].append((end - middle) * 1000)
    for operation, times in measurements.items():
        record_testsuite_property(operation + "_n", len(times))
        record_testsuite_property(operation + "_median_ms", round(median(times), 2))
        record_testsuite_property(operation + "_max_ms", round(max(times), 2))

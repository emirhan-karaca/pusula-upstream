import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Barrier
from time import sleep

import pytest
from app.industrial.worker import claim, run_once
from test_orchestration import Case, connect
from test_supplier_outreach import open_campaign

pytestmark = pytest.mark.skipif(
    os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL"
)


@pytest.fixture
def case(pg, tmp_path):
    with ExitStack() as stack:
        yield Case(pg, stack, tmp_path)


def setup_call(case, sid="A", operation="image"):
    dsn = open_campaign(case, [sid])
    assert run_once(dsn) == "recorded"
    sleep(0.15)
    assert run_once(dsn) == "recorded"
    with connect(dsn) as conn:
        job = claim(conn)
        principal = conn.execute("SELECT session_user::regrole::oid").fetchone()[0]
    case.owner.execute(
        """INSERT INTO model_gate.permits
      SELECT t.id,%s,t.organization_id,t.campaign_id,t.revision,m.id,
       CASE WHEN d.content IS NULL THEN sha256(convert_to(m.body,'UTF8')) ELSE sha256(d.content) END,%s,now()+interval '1 hour'
      FROM procurement.tasks t JOIN industrial.messages m ON (m.organization_id,m.conversation_id)=(t.organization_id,t.conversation_id)
      LEFT JOIN procurement.delivered_media d ON (d.organization_id,d.message_id)=(m.organization_id,m.id)
      WHERE t.id=%s AND m.sender='supplier'""",
        (principal, operation, job[0]),
    )
    keys = [
        "project",
        "org/" + str(case.org),
        "campaign/" + str(case.org) + "/" + case.id,
        "model/"
        + (
            "meta/muse-voice-transcribe-1.0"
            if operation == "voice"
            else "meta/muse-glimmer-30b"
        ),
    ]
    for key in keys:
        case.owner.execute(
            "INSERT INTO model_gate.limits VALUES(%s,10,100,10) ON CONFLICT(scope) DO UPDATE SET usd=10,calls=100,slots=10",
            (key,),
        )
    return dsn, job


def reserve(conn, job):
    return conn.execute("SELECT procurement.reserve_model(%s,%s,%s)", job).fetchone()[0]


def test_single_reservation_and_uncertain_spend(case):
    dsn, job = setup_call(case)
    gate = Barrier(2)

    def race(_):
        with connect(dsn) as conn:
            gate.wait(timeout=5)
            return reserve(conn, job)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(race, range(2)))
    assert sum(bool(r) for r in results) == 1
    assert set(next(r for r in results if r)) == {
        "model",
        "operation",
        "message",
        "digest",
        "content",
        "max_tokens",
    }
    with connect(dsn) as conn:
        conn.execute("SELECT procurement.settle_model(%s,NULL,NULL,NULL)", (job[0],))
        assert case.owner.execute(
            "SELECT status,actual,reserved>0 FROM model_gate.calls WHERE task=%s",
            (job[0],),
        ).fetchone() == ("unknown", None, True)
        for _ in range(2):
            conn.execute("SELECT procurement.settle_model(%s,0.001,30,12)", (job[0],))
    assert case.owner.execute(
        "SELECT count(*) FROM industrial.ai_usage WHERE id=%s", (str(job[0]),)
    ).fetchone() == (1,)


@pytest.mark.parametrize(
    "reason",
    ["cancel", "budget", "wrong_source", "another_worker", "wrong_model", "lease"],
)
def test_gate_denies_before_dispatch(case, reason):
    dsn, job = setup_call(case)
    if reason == "cancel":
        assert case.cmd("cancel").status_code == 200
    if reason == "budget":
        case.owner.execute("UPDATE model_gate.limits SET usd=0 WHERE scope='project'")
    if reason == "wrong_source":
        case.owner.execute(
            "UPDATE model_gate.permits SET digest=sha256('invalid'::bytea) WHERE task=%s",
            (job[0],),
        )
    if reason == "another_worker":
        dsn = case.worker()
    if reason == "wrong_model":
        case.owner.execute(
            "UPDATE model_gate.permits SET operation='voice' WHERE task=%s", (job[0],)
        )
    if reason == "lease":
        case.expire_lease()
    with connect(dsn) as conn:
        assert reserve(conn, job) is None


def test_text_permission_exposes_only_delivered_message(case):
    dsn, job = setup_call(case, "s12", "text")
    with connect(dsn) as conn:
        source = reserve(conn, job)
    import base64

    assert (
        source["operation"] == "text"
        and base64.b64decode(source["content"]).decode()
        == "Önce gizlilik sözleşmesini imzalamanızı istiyoruz."
    )

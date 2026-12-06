"""Provision and serve the loopback-only manual QA sandbox."""

import argparse
import json
import re
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from secrets import token_hex, token_urlsafe
from uuid import UUID

import psycopg
from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from psycopg import sql
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict
from sqlalchemy.engine import make_url
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import Settings
from app.industrial.api import create_router
from app.industrial.local import BACKEND, database_url, local_config, migrate
from app.industrial.manual_qa import FIXTURES, SAMPLES, routes
from app.industrial.model_broker import analyze
from app.industrial.provision_worker import provision
from app.industrial.seed import seed, stable_id
from app.industrial.store import IndustrialDatabase
from app.industrial.worker import claim

RUNTIME = BACKEND / ".venv"
NAME = re.compile(r"pusula_manual_qa_[0-9a-f]{12}")
FRONTEND = "http://127.0.0.1:3225"
PORT = 8225
QA_FUNCTIONS = Path(__file__).with_name("manual_qa_functions.sql")


class QAServerSettings(Settings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")


def dsn(config, name, *, owner=False):
    return make_url(database_url(config, owner=owner, db=name)).set(
        drivername="postgresql"
    )


def state_info(state: Path):
    state = state.resolve()
    if state.parent != RUNTIME.resolve() or not NAME.fullmatch(state.name):
        raise ValueError("Invalid local QA state")
    doc = json.loads((state / "state.json").read_text("utf8"))
    if doc["database"] != state.name or not re.fullmatch(
        r"\.env\.worker\.proc_worker_[a-f0-9]{32}", doc["worker"]
    ):
        raise ValueError("Invalid local QA configuration")
    return state, doc


def setup() -> Path:
    from hashlib import sha256

    name = "pusula_manual_qa_" + token_hex(6)
    state = RUNTIME / name
    state.mkdir(mode=0o700)
    config = local_config()
    database = database_url(config, owner=True, db=name)
    with psycopg.connect(
        dsn(config, "postgres", owner=True).render_as_string(hide_password=False),
        autocommit=True,
    ) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    migrate(database)
    demo_password = token_urlsafe(18)
    seed(
        database,
        {
            "demirtas": demo_password,
            "atlas": token_urlsafe(24),
            "demirtas-viewer": token_urlsafe(24),
        },
    )
    target = dsn(config, name, owner=True)
    org = stable_id("demirtas")
    user = stable_id("demirtas:user")
    campaign = "LOCAL-QA"
    participant = "LOCAL-QA-PARTICIPANT"
    with psycopg.connect(
        target.render_as_string(hide_password=False), autocommit=True
    ) as conn:
        conn.execute(Path(__file__).with_name("manual_qa.sql").read_text("utf8"))
        conn.execute(QA_FUNCTIONS.read_text("utf8"))
        with conn.transaction():
            conn.execute(
                """INSERT INTO industrial.purchase_requests
                SELECT organization_id,%s,material_id,4,deadline,destination,required_certificate,created_at
                FROM industrial.purchase_requests WHERE organization_id=%s AND material_id='rul'
                ORDER BY id LIMIT 1""",
                (campaign, org),
            )
            conn.execute(
                """INSERT INTO industrial.rfq_campaigns(organization_id,id,request_id,status,created_at)
                VALUES(%s,%s,%s,'draft',clock_timestamp())""",
                (org, campaign, campaign),
            )
            conn.execute(
                """INSERT INTO industrial.campaign_suppliers(organization_id,id,campaign_id,supplier_id)
                VALUES(%s,%s,%s,'A')""",
                (org, participant, campaign),
            )
            worker_file = provision(conn, org, campaign, target, state)
            worker = worker_file.name.removeprefix(".env.worker.")
            conn.execute(
                """INSERT INTO manual_qa.scope VALUES(%s,%s,%s,%s,%s::regrole::oid)""",
                (org, user, campaign, participant, worker),
            )
            for filename, expected in SAMPLES.items():
                if sha256((FIXTURES / filename).read_bytes()).hexdigest() != expected:
                    raise ValueError("QA fixture digest mismatch")
                conn.execute(
                    "INSERT INTO manual_qa.images VALUES(%s,decode(%s,'hex'))",
                    (filename, expected),
                )
            for scope in (
                "project",
                f"org/{org}",
                f"campaign/{org}/{campaign}",
                "model/meta/muse-glimmer-30b",
                "model/meta/muse-voice-transcribe-1.0",
            ):
                conn.execute(
                    "INSERT INTO model_gate.limits VALUES(%s,0.50,100,1)", (scope,)
                )
    (state / "state.json").write_text(
        json.dumps({"database": name, "worker": worker_file.name}), "utf8"
    )
    (state / "test-account.txt").write_text(
        f"QA: {FRONTEND}/local-qa\nKullanıcı: demirtas\nParola: {demo_password}\n",
        encoding="utf8",
    )
    return state


def upgrade(state: Path) -> None:
    _, info = state_info(state)
    config = local_config()
    name = info["database"]
    target = dsn(config, name, owner=True)
    with psycopg.connect(target.render_as_string(hide_password=False)) as conn:
        ready = conn.execute(
            """SELECT current_database(),to_regnamespace('manual_qa'),
                EXISTS (SELECT FROM procurement.tasks WHERE state='leased' AND lease_until>clock_timestamp())"""
        ).fetchone()
        if ready is None:
            raise ValueError("Local QA schema unavailable")
        existing, schema, busy = ready
        if existing != name or schema is None or busy:
            raise ValueError("Local QA must be idle before upgrading")
    migrate(database_url(config, owner=True, db=name))
    with psycopg.connect(target.render_as_string(hide_password=False)) as conn:
        conn.execute(QA_FUNCTIONS.read_text("utf8"))


def app_for(state: Path) -> FastAPI:
    _, info = state_info(state)
    url = database_url(local_config(), db=info["database"])
    settings = QAServerSettings(
        model_provider="fake",
        industrial_demo_auth=True,
        industrial_secure_cookie=False,
        cors_origins=[FRONTEND],
        openrouter_api_key=SecretStr(""),
    )
    db = IndustrialDatabase(url)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            db.check_role()
            yield
        finally:
            db.engine.dispose()

    app = FastAPI(
        title="Pusula Manual QA",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[FRONTEND],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    app.include_router(
        create_router(settings, db, local_qa=partial(routes, state=state))
    )

    @app.get("/health")
    def health():
        return {"mode": "manual_qa", "status": "ok"}

    return app


def work(state: Path, task: UUID) -> str:
    state, info = state_info(state)
    login = dotenv_values(state / info["worker"]).get("PROCUREMENT_WORKER_DSN")
    local = dotenv_values(BACKEND / ".env")
    key = local.get("INDUSTRIAL_OPENROUTER_API_KEY") or local.get("OPENROUTER_API_KEY")
    if not key or not login:
        return "unconfirmed"
    url = make_url(login)
    if (
        url.database != state.name
        or url.host != "127.0.0.1"
        or url.username != info["worker"].removeprefix(".env.worker.")
    ):
        return "denied"
    with psycopg.connect(login, autocommit=True, connect_timeout=5) as conn:
        with conn.transaction() as tx:
            job = claim(conn)
            if job is None or job[0] != task:
                raise psycopg.Rollback(tx)
            conn.execute("SELECT manual_qa.extend_voice_lease(%s,%s,%s)", job)
        if job is None or job[0] != task:
            return "denied"
        voice_text = conn.execute(
            "SELECT manual_qa.is_voice_text(%s)", (task,)
        ).fetchone()
        return analyze(
            conn,
            job,
            SecretStr(key),
            voice_transcript=bool(voice_text and voice_text[0]),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["setup", "upgrade", "serve", "work"])
    parser.add_argument("state", type=Path, nargs="?")
    parser.add_argument("task", type=UUID, nargs="?")
    args = parser.parse_args()
    if args.operation == "setup":
        print(setup())
        return
    if not args.state:
        parser.error("state is required")
    if args.operation == "upgrade":
        upgrade(args.state)
        return
    if args.operation == "serve":
        import uvicorn

        uvicorn.run(
            app_for(args.state),
            host="127.0.0.1",
            port=PORT,
            proxy_headers=False,
            access_log=False,
        )
    else:
        if args.task is None:
            parser.error("task is required")
        try:
            print(work(args.state, args.task), flush=True)
        except (psycopg.Error, OSError, ValueError):
            print("unconfirmed", flush=True)


if __name__ == "__main__":
    main()

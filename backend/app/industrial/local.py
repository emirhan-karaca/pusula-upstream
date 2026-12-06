"""Setup and run the local Compose-backed demo. The owner credentials stay in this CLI."""

import argparse
import json
import os
from pathlib import Path
from secrets import token_urlsafe

from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from app.industrial.seed import seed

BACKEND = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND / ".env.industrial"
PASSWORD_KEYS = {
    "demirtas": "PUSULA_DEMO_A_PASSWORD",
    "atlas": "PUSULA_DEMO_B_PASSWORD",
    "demirtas-viewer": "PUSULA_DEMO_VIEWER_PASSWORD",
}


class LocalEnvironment(dict[str, str | None]):
    def __repr__(self) -> str:
        return "<local industrial environment>"


def local_config():
    return LocalEnvironment(dotenv_values(ENV_FILE))


def database_url(config, *, owner=False, db="pusula") -> str:
    return URL.create(
        "postgresql+psycopg",
        username="pusula_owner" if owner else "pusula_app",
        host="127.0.0.1",
        password=config[
            "PUSULA_PG_ADMIN_PASSWORD" if owner else "PUSULA_PG_APP_PASSWORD"
        ],
        port=int(config.get("PUSULA_PG_PORT", "55432")),
        database=db,
    ).render_as_string(hide_password=False)


def generate_env():
    fields = [
        "PUSULA_PG_ADMIN_PASSWORD",
        "PUSULA_PG_APP_PASSWORD",
        *PASSWORD_KEYS.values(),
    ]
    content = "PUSULA_PG_PORT=55432\n" + "".join(
        f"{key}={token_urlsafe(32)}\n" for key in fields
    )
    try:
        descriptor = os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(".env.industrial already exists")
    else:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
        print("Created .env.industrial")


def ensure_role(url: str, password: str):
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as conn:
            role = conn.execute(
                text("""
                SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolinherit
                FROM pg_roles WHERE rolname = 'pusula_app'
            """)
            ).one_or_none()
            if role is None:
                with conn.connection.driver_connection.cursor() as cursor:
                    cursor.execute(
                        sql.SQL(
                            "CREATE ROLE pusula_app LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                        ).format(sql.Literal(password))
                    )
            elif any(role):
                raise RuntimeError(
                    "Existing runtime role has elevated database privileges"
                )
    finally:
        engine.dispose()


def migrate(url: str, action="upgrade", revision="head"):
    previous = os.environ.get("INDUSTRIAL_MIGRATION_URL")
    os.environ["INDUSTRIAL_MIGRATION_URL"] = url
    try:
        config = Config(str(BACKEND / "alembic.ini"))
        getattr(command, action)(config, revision)
    finally:
        if previous is None:
            os.environ.pop("INDUSTRIAL_MIGRATION_URL", None)
        else:
            os.environ["INDUSTRIAL_MIGRATION_URL"] = previous


def passwords(config):
    return {username: config[key] for username, key in PASSWORD_KEYS.items()}


def bootstrap(config):
    url = database_url(config, owner=True)
    ensure_role(url, config["PUSULA_PG_APP_PASSWORD"])
    migrate(url)
    return seed(url, passwords(config))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["init-env", "bootstrap", "seed", "serve"])
    parser.add_argument("--port", type=int, default=8200)
    parser.add_argument("--database", default="pusula")
    args = parser.parse_args()
    if args.operation == "init-env":
        generate_env()
        return

    config = local_config()
    if args.operation == "bootstrap":
        print(json.dumps(bootstrap(config)))
    elif args.operation == "seed":
        print(json.dumps(seed(database_url(config, owner=True), passwords(config))))
    else:
        import uvicorn

        # Leave the pre-existing invoice service and SQLite data in place.
        os.environ["INDUSTRIAL_DATABASE_URL"] = database_url(config, db=args.database)
        os.environ["INDUSTRIAL_DEMO_AUTH"] = "true"
        os.environ["MODEL_PROVIDER"] = "fake"
        os.environ["DATABASE_URL"] = "sqlite:///:memory:"
        os.environ["CORS_ORIGINS"] = json.dumps(
            [
                "http://127.0.0.1:3202",
                "http://localhost:3202",
                "http://127.0.0.1:3212",
                "http://localhost:3212",
            ]
        )
        uvicorn.run(
            "app.main:app",
            host="127.0.0.1",
            port=args.port,
            proxy_headers=False,
            access_log=False,
        )


if __name__ == "__main__":
    main()

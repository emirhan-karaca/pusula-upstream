"""Start the Compose runtime with separate owner and application database credentials."""

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy.engine import URL

from app.industrial.local import ensure_role, migrate


def secret(name: str) -> str:
    value = (Path("/run/secrets") / name).read_text().strip()
    if len(value.encode()) < 16:
        raise SystemExit(f"Configure a password of at least 16 bytes for {name}.")
    return value


def dsn(username: str, password: str) -> str:
    return URL.create("postgresql+psycopg", username=username, password=password,
                      host="postgres", port=5432, database="pusula").render_as_string(hide_password=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["serve", "migrate", "onboard"])
    args, remaining = parser.parse_known_args()
    if args.operation == "onboard":
        os.environ["PUSULA_PILOT_OWNER_DATABASE_URL"] = dsn("pusula_owner", secret("pg_admin"))
        os.execv(sys.executable, [sys.executable, "-m", "app.industrial.live_onboarding", *remaining])
    if remaining:
        parser.error("Unexpected arguments")
    password = secret("pg_app")
    if args.operation == "migrate":
        owner = dsn("pusula_owner", secret("pg_admin"))
        ensure_role(owner, password)
        migrate(owner)
        return
    os.environ["INDUSTRIAL_DATABASE_URL"] = dsn("pusula_app", password)
    os.execv(sys.executable, [sys.executable, "-m", "uvicorn", "app.main:app",
                             "--host", "0.0.0.0", "--port", "8200", "--no-proxy-headers"])


if __name__ == "__main__":
    main()

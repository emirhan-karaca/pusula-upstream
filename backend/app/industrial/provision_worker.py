"""Operator-only local provisioning. Credentials are never returned by the web API."""

import argparse
import os
import secrets
import sys
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg import Connection, sql
from sqlalchemy.engine import URL, make_url

from app.industrial.local import BACKEND, database_url, local_config


def provision(
    conn: Connection, org: UUID, campaign: str, target: URL, directory: Path
) -> Path:
    principal = "proc_worker_" + uuid4().hex
    secret = secrets.token_urlsafe(40)
    path = directory / (".env.worker." + principal)
    verifier = conn.pgconn.encrypt_password(
        secret.encode(), principal.encode(), b"scram-sha-256"
    ).decode()
    login = target.set(
        drivername="postgresql", username=principal, password=secret
    ).render_as_string(hide_password=False)
    with conn.transaction():
        conn.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN NOINHERIT NOBYPASSRLS NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}"
            ).format(sql.Identifier(principal), sql.Literal(verifier))
        )
        conn.execute(
            sql.SQL("GRANT pusula_job_api TO {} WITH INHERIT TRUE, SET FALSE").format(
                sql.Identifier(principal)
            )
        )
        conn.execute(
            """INSERT INTO procurement.worker_assignments(principal,organization_id,campaign_id,database_oid,principal_oid)
                      SELECT %s,%s,%s,oid,%s::regrole::oid FROM pg_database WHERE datname=current_database()""",
            (principal, org, campaign, principal),
        )
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            output.write(f"PROCUREMENT_WORKER_DSN={login}\n")
            output.flush()
            os.fsync(output.fileno())
    return path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--organization", type=UUID, required=True)
    parser.add_argument("--campaign", required=True)
    args = parser.parse_args()
    target = make_url(database_url(local_config(), owner=True)).set(
        drivername="postgresql"
    )
    try:
        with psycopg.connect(
            target.render_as_string(hide_password=False), autocommit=True
        ) as conn:
            path = provision(conn, args.organization, args.campaign, target, BACKEND)
    except (psycopg.Error, OSError):
        print("Worker provisioning failed.", file=sys.stderr)
        return 1
    print(path.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())

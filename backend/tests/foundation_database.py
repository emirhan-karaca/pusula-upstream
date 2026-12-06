"""Disposable PostgreSQL databases for API and browser integration tests."""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from psycopg import sql
from sqlalchemy import create_engine

from app.industrial.local import database_url, local_config, migrate, passwords
from app.industrial.seed import seed


@contextmanager
def temporary_database(config):
    identifier = "pusula_test_" + uuid4().hex[:16]
    admin = create_engine(
        database_url(config, owner=True, db="postgres"),
        isolation_level="AUTOCOMMIT",
        hide_parameters=True,
    )
    try:
        with (
            admin.connect() as conn,
            conn.connection.driver_connection.cursor() as cursor,
        ):
            cursor.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(identifier))
            )
        try:
            yield identifier
        finally:
            with (
                admin.connect() as conn,
                conn.connection.driver_connection.cursor() as cursor,
            ):
                cursor.execute(
                    sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                        sql.Identifier(identifier)
                    )
                )
    finally:
        admin.dispose()


def run_playwright() -> int:
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    config = local_config()
    with temporary_database(config) as identifier:
        owner_url = database_url(config, owner=True, db=identifier)
        migrate(owner_url)
        seed(owner_url, passwords(config))
        return subprocess.run(
            [
                "node",
                "node_modules/@playwright/test/cli.js",
                "test",
                "--config=playwright.foundation.config.ts",
                *sys.argv[1:],
            ],
            cwd=frontend,
            env={**os.environ, "PUSULA_PLAYWRIGHT_DATABASE": identifier},
        ).returncode


if __name__ == "__main__":
    sys.exit(run_playwright())

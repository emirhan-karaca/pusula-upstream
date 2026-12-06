"""Provision a bounded synthetic worker for the disposable browser test only."""

import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
from app.industrial.local import database_url, local_config
from app.industrial.provision_worker import provision
from app.industrial.seed import stable_id
from psycopg import sql
from sqlalchemy.engine import make_url


def main() -> int:
    database = os.environ.get("PUSULA_PLAYWRIGHT_DATABASE", "")
    if not re.fullmatch(r"pusula_test_[0-9a-f]{16}", database):
        return 2
    budget = {"discovery": 1, "outreach": 8}.get(sys.argv[1])
    if budget is None:
        return 2
    admin = make_url(database_url(local_config(), owner=True, db=database)).set(
        drivername="postgresql"
    )
    with (
        psycopg.connect(
            admin.render_as_string(hide_password=False), autocommit=True
        ) as conn,
        TemporaryDirectory() as tmp,
    ):
        path = provision(conn, stable_id("atlas"), "ATLAS-RFQ-01", admin, Path(tmp))
        try:
            return subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.industrial.worker",
                    "--credentials",
                    str(path),
                    "--poll-seconds",
                    "10",
                    "--max-jobs",
                    str(budget),
                ],
                capture_output=True,
                check=False,
                timeout=18,
            ).returncode
        finally:
            principal = path.name.removeprefix(".env.worker.")
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(principal)))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, psycopg.Error, subprocess.TimeoutExpired):
        sys.exit(1)

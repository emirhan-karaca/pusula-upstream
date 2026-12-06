"""One bounded synthetic job. The process only receives a scoped worker DSN."""

import argparse
import sys
import time
from pathlib import Path
from uuid import UUID

import psycopg
from dotenv import dotenv_values
from psycopg import Connection

from app.industrial.outreach_contracts import (
    LeasedTool,
    OfflineQuoteModel,
    QuoteModel,
    ReceivedEvidence,
    ReceivedMedia,
)


def claim(conn: Connection) -> tuple[UUID, UUID, int] | None:
    with conn.transaction():
        row = conn.execute("SELECT * FROM procurement.claim()").fetchone()
        return (row[0], row[1], row[2]) if row else None


def perform(conn: Connection, task: UUID, lease: UUID, revision: int) -> str:
    with conn.transaction():
        row = conn.execute(
            "SELECT procurement.perform_tool(%s,%s,%s,'synthetic.review','internal',ARRAY['material','quantity','deadline'])",
            (task, lease, revision),
        ).fetchone()
        if row is None:
            raise RuntimeError("Missing gateway result")
        return str(row[0])


def execute(conn: Connection, job: tuple[UUID, UUID, int], model: QuoteModel) -> str:
    row = conn.execute("SELECT procurement.job_input(%s,%s,%s)", job).fetchone()
    if not row or not row[0]:
        return "denied"
    tool = LeasedTool.model_validate(row[0]).tool
    if tool in {"synthetic.review", "discover_suppliers"}:
        result = conn.execute(
            "SELECT procurement.execute_job(%s,%s,%s)", job
        ).fetchone()
    else:
        proposal = None
        if tool == "extract_quote":
            media = (
                ReceivedMedia.model_validate(row[0]["media"])
                if row[0].get("media")
                else None
            )
            proposal = model.extract(
                ReceivedEvidence.model_validate(row[0]["evidence"]), media
            ).model_dump_json()
        result = conn.execute(
            "SELECT procurement.outreach_effect(%s,%s,%s,%s,%s::jsonb)",
            (*job, tool, proposal),
        ).fetchone()
    return str(result[0]) if result else "denied"


def run_once(dsn: str) -> str:
    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
        job = claim(conn)
        if not job:
            return "idle"
        return execute(conn, job, OfflineQuoteModel())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--max-jobs", type=int, default=1, metavar="1..600")
    parser.add_argument(
        "--poll-seconds",
        type=int,
        default=0,
        metavar="0..3600",
        help="Wait for eligible work for this bounded interval (default: one attempt)",
    )
    args = parser.parse_args()
    if not 0 <= args.poll_seconds <= 3600 or not 1 <= args.max_jobs <= 600:
        parser.error("Worker window or task budget out of bounds")
    dsn = dotenv_values(args.credentials).get("PROCUREMENT_WORKER_DSN")
    if not dsn:
        print("Worker credentials unavailable.", file=sys.stderr)
        return 2
    try:
        until = time.monotonic() + args.poll_seconds
        processed = 0
        while True:
            result = run_once(dsn)
            remaining = until - time.monotonic()
            if result == "recorded":
                processed += 1
            if result == "denied" or processed >= args.max_jobs or remaining <= 0:
                break
            if result == "idle":
                time.sleep(min(0.5, remaining))
    except (psycopg.Error, RuntimeError, ValueError):
        print("Worker transaction unavailable.", file=sys.stderr)
        return 1
    print(result)
    return int(result == "denied")


if __name__ == "__main__":
    sys.exit(main())

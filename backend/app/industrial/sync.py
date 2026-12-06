from collections.abc import Callable
from time import perf_counter
from uuid import UUID, uuid4

from sqlalchemy import func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from app.industrial import tables as tbl
from app.industrial.contracts import SyncReport
from app.industrial.erp_contract import ERPBatch, Issue, RejectedBatch
from app.industrial.ingestion import persist_batch
from app.industrial.store import Identity, now


class StaleRevision(Exception):
    pass


def save_status(conn: Connection, org_id: UUID, source: str, report: SyncReport):
    at = now()
    failed = bool(report.issues)
    values = dict(
        status="error" if failed else "connected",
        last_attempt=at,
        report=report.model_dump(mode="json"),
    )
    statement = pg_insert(tbl.erp_connections).values(
        organization_id=org_id, id=source, **values, last_sync=None if failed else at
    )
    if not failed:
        values["last_sync"] = at
    conn.execute(
        statement.on_conflict_do_update(
            index_elements=["organization_id", "id"], set_=values
        )
    )


def synchronize(
    conn: Connection,
    actor: Identity,
    org,
    source: str,
    fetch: Callable[[], ERPBatch],
    request_id: str,
    fingerprint: str,
) -> SyncReport:
    started = perf_counter()
    try:
        with conn.begin_nested():
            changes = persist_batch(conn, org, fetch(), source)
        report = SyncReport(
            changes=changes, elapsedMs=round((perf_counter() - started) * 1000)
        )
    except RejectedBatch as error:
        report = SyncReport(
            issues=error.issues, elapsedMs=round((perf_counter() - started) * 1000)
        )

    org_id = actor.organization_id
    save_status(conn, org_id, source, report)
    at = now()
    revision = org["revision"] + 1
    as_of = conn.scalar(
        select(func.max(tbl.inventory.c.as_of)).where(
            tbl.inventory.c.organization_id == org_id
        )
    )
    conn.execute(
        update(tbl.organizations)
        .where(tbl.organizations.c.id == org_id)
        .values(
            revision=revision,
            updated_at=at,
            as_of=max(org["as_of"], as_of or org["as_of"]),
        )
    )
    conn.execute(
        insert(tbl.audit_logs).values(
            organization_id=org_id,
            id=str(uuid4()),
            actor_id=actor.user_id,
            action=source,
            outcome="rejected" if report.issues else "success",
            occurred_at=at,
            summary={
                "changed": sum(report.changes.values()),
                "issueCount": len(report.issues),
            },
        )
    )
    if not report.issues:
        conn.execute(
            insert(tbl.command_receipts).values(
                organization_id=org_id,
                id=request_id,
                fingerprint=fingerprint,
                revision=revision,
                created_at=at,
            )
        )
    return report


def lock_organization(
    conn: Connection, actor: Identity, revision: int, request_id: str, fingerprint: str
):
    org = (
        conn.execute(
            select(tbl.organizations)
            .where(tbl.organizations.c.id == actor.organization_id)
            .with_for_update()
        )
        .mappings()
        .one()
    )
    receipt = (
        conn.execute(
            select(tbl.command_receipts).where(
                tbl.command_receipts.c.organization_id == actor.organization_id,
                tbl.command_receipts.c.id == request_id,
            )
        )
        .mappings()
        .one_or_none()
    )
    if receipt:
        if receipt["fingerprint"] != fingerprint:
            raise StaleRevision
        return None
    if org["revision"] != revision:
        raise StaleRevision
    return org


def fetch_synthetic(connector):
    try:
        return connector.fetch()
    except (OSError, ValueError, KeyError, StopIteration) as error:
        raise RejectedBatch(Issue(code="synthetic_source_unavailable")) from error

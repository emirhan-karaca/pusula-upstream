from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy import Table, create_engine, select, text
from sqlalchemy.engine import Connection

SESSION_COOKIE = "pusula_industrial_session"
API_PREFIX = "/api/v2/industrial"
SESSION_SECONDS = 8 * 3600


def now() -> datetime:
    return datetime.now(UTC)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def rows_for(conn: Connection, table: Table, organization_id: UUID):
    return (
        conn.execute(select(table).where(table.c.organization_id == organization_id))
        .mappings()
        .all()
    )


def records_for(conn: Connection, table: Table, organization_id: UUID):
    return {row["id"]: dict(row) for row in rows_for(conn, table, organization_id)}


@dataclass(frozen=True)
class Identity:
    organization_id: UUID
    user_id: UUID
    access_role: str
    display_name: str


def bind_session(connection: Connection, session_digest: str) -> None:
    connection.execute(
        text("SELECT set_config('pusula.session_digest', :value, true)"),
        {"value": session_digest},
    )


def end_session(connection: Connection, session_digest: str) -> None:
    bind_session(connection, session_digest)
    connection.execute(text("SELECT industrial.end_session()"))


def identity(connection: Connection, session_digest: str | None) -> Identity | None:
    if session_digest is None:
        return None
    bind_session(connection, session_digest)
    row = (
        connection.execute(text("SELECT * FROM industrial.request_identity()"))
        .mappings()
        .one_or_none()
    )
    return Identity(**row) if row is not None else None


class IndustrialDatabase:
    def __init__(self, url: str):
        self.engine = create_engine(
            url,
            pool_pre_ping=True,
            hide_parameters=True,
            connect_args={"connect_timeout": 5},
        )
        if self.engine.dialect.name != "postgresql":
            self.engine.dispose()
            raise ValueError("Industrial API requires PostgreSQL")

    def check_role(self):
        with self.engine.connect() as connection:
            safe = connection.execute(
                text("""
                SELECT current_user = 'pusula_app' AND NOT r.rolsuper AND NOT r.rolbypassrls
                    AND NOT r.rolcreaterole AND NOT r.rolcreatedb AND NOT r.rolinherit
                    AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)
                    AND (
                        SELECT count(*) = 8 AND bool_and(t.relowner <> r.oid AND t.relrowsecurity AND t.relforcerowsecurity)
                        FROM pg_class t JOIN pg_namespace s ON s.oid=t.relnamespace
                        WHERE s.nspname='procurement' AND t.relkind='r'
                          AND t.relname IN ('worker_assignments','authorizations','tasks','events','discovery_candidates','delivered_media','quote_versions','handoffs')
                    )
                    AND NOT has_function_privilege(r.oid,to_regprocedure('procurement.claim()'),'EXECUTE')
                    AND NOT has_schema_privilege(r.oid,'supplier_sim','USAGE')
                    AND NOT has_function_privilege(r.oid,to_regprocedure('procurement.job_input(uuid,uuid,bigint)'),'EXECUTE')
                    AND NOT has_table_privilege(r.oid,to_regclass('procurement.worker_assignments'),'SELECT')
                    AND (
                        SELECT count(*) >= 24 AND bool_and(t.relowner <> r.oid AND t.relrowsecurity AND t.relforcerowsecurity)
                        FROM pg_class t JOIN pg_namespace s ON s.oid = t.relnamespace
                        WHERE s.nspname = 'industrial' AND t.relkind = 'r'
                          AND t.relname NOT IN ('users', 'memberships', 'sessions', 'rate_limits')
                    )
                FROM pg_roles r WHERE r.rolname = current_user
            """)
            ).scalar()
            if not safe:
                raise RuntimeError(
                    "Industrial API must use the restricted runtime role after migrations"
                )

    def rate_allowed(self, key: str, limit: int) -> bool:
        with self.engine.begin() as connection:
            return connection.execute(
                text("SELECT industrial.take_rate(:bucket, :maximum)"),
                {"bucket": digest(key), "maximum": limit},
            ).scalar_one()

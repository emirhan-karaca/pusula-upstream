"""Initial policy definitions shared by revisions 0001 and 0002."""

from alembic import op


def protect(
    table: str,
    *,
    key: str = "organization_id",
    write: bool = False,
    update: str | bool = True,
):
    name = f"industrial.{table}"
    same_org = f"{key} = (SELECT organization_id FROM industrial.request_identity())"
    write_scope = f"{same_org} AND (SELECT access_role FROM industrial.request_identity()) = 'planner'"
    op.execute(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_read ON {name} FOR SELECT TO pusula_app USING ({same_org})"
    )
    op.execute(f"GRANT SELECT ON {name} TO pusula_app")
    if write and key != "id":
        op.execute(
            f"CREATE POLICY tenant_insert ON {name} FOR INSERT TO pusula_app WITH CHECK ({write_scope})"
        )
        op.execute(f"GRANT INSERT ON {name} TO pusula_app")
    if write and update:
        op.execute(
            f"CREATE POLICY tenant_update ON {name} FOR UPDATE TO pusula_app USING ({write_scope}) WITH CHECK ({write_scope})"
        )
        columns = f" ({update})" if isinstance(update, str) else ""
        op.execute(f"GRANT UPDATE{columns} ON {name} TO pusula_app")


def require_empty(tables: tuple[str, ...]):
    for table in tables:
        if (
            op.get_bind()
            .exec_driver_sql(f"SELECT EXISTS (SELECT 1 FROM industrial.{table})")
            .scalar_one()
        ):
            raise RuntimeError(
                "Back up and restore into a separate database. Downgrade is restricted to empty tables."
            )

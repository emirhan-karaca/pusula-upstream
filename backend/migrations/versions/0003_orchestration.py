"""Scoped local procurement orchestration. Runtime principals never own tables."""

from pathlib import Path

from alembic import op
from migrations.tenant_policies import require_empty

revision = "0003_orchestration"
down_revision = "0002_procurement"
branch_labels = None
depends_on = None
SQL = Path(__file__).with_name("orchestration_v1")
SOURCES = {
    "inventory": "id",
    "stock_movements": "material_id",
    "open_purchase_orders": "material_id",
    "expected_arrivals": "material_id",
    "production_requirements": "material_id",
    "stock_forecasts": "id",
    "materials": "id",
    "purchase_requests": "id",
    "campaign_suppliers": "campaign_id",
}


def execute(statement: str) -> None:
    op.get_bind().exec_driver_sql(statement, execution_options={"no_parameters": True})


def upgrade() -> None:
    for filename in ("schema", "scope", "campaign", "worker", "changes"):
        execute((SQL / f"{filename}.sql").read_text(encoding="utf-8"))
    for table, key in SOURCES.items():
        execute(f"""CREATE TRIGGER procurement_need_change AFTER INSERT OR UPDATE OR DELETE
            ON industrial.{table} FOR EACH ROW EXECUTE FUNCTION procurement.need_change('{key}')""")


def downgrade() -> None:
    # A populated foundation or authorization ledger must be restored separately.
    require_empty(("rfq_campaigns",))
    for table in SOURCES:
        execute(f"DROP TRIGGER procurement_need_change ON industrial.{table}")
    for table in (
        "rfq_campaigns",
        "purchase_requests",
        "materials",
        "stock_forecasts",
        "campaign_suppliers",
        "command_receipts",
        "audit_logs",
    ):
        execute(f"DROP POLICY orchestration_scope ON industrial.{table}")
    execute("DROP SCHEMA procurement CASCADE")
    execute("""ALTER TABLE industrial.rfq_campaigns DROP COLUMN version,
        DROP COLUMN revision, DROP CONSTRAINT rfq_campaigns_status_check,
        ADD CHECK (status IN ('awaiting_approval','running','completed'))""")
    # Explicitly scoped cleanup. The cluster roles may also serve another database.
    execute("REVOKE ALL ON SCHEMA industrial FROM pusula_dispatch")
    execute("REVOKE ALL ON FUNCTION industrial.request_identity() FROM pusula_dispatch")
    for table in (
        "rfq_campaigns",
        "purchase_requests",
        "materials",
        "stock_forecasts",
        "campaign_suppliers",
        "command_receipts",
        "audit_logs",
    ):
        execute(f"REVOKE ALL PRIVILEGES ON industrial.{table} FROM pusula_dispatch")

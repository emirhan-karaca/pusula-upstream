"""Versioned live ERP imports, preview plans and read-only connector cursors."""

from alembic import op

from migrations.tenant_policies import protect, require_empty

revision = "0016_data_gateway"
down_revision = "0015_live_pilot_accounts"
branch_labels = None
depends_on = None

PROVENANCE = (
    "suppliers", "supplier_performance", "materials", "inventory", "stock_movements",
    "open_purchase_orders", "expected_arrivals", "production_requirements",
    "documents", "purchase_records",
)
LIVE_PLANNER = """organization_id IN (
  SELECT organization_id FROM industrial.request_identity() i
  JOIN industrial.organizations o ON o.id=i.organization_id
  WHERE i.access_role='planner' AND o.dataset='live'
)"""


def upgrade():
    for table in PROVENANCE:
        op.execute(f"ALTER TABLE industrial.{table} ADD COLUMN source_version bigint NOT NULL DEFAULT 1")
    op.execute("""
        ALTER TABLE industrial.erp_connections DROP CONSTRAINT erp_connections_id_check,
        ADD CONSTRAINT erp_connections_id_check CHECK (id IN ('synthetic','excel_csv','erp_live'))
    """)
    for table in ("suppliers", "purchase_records"):
        op.execute(f"GRANT INSERT ON industrial.{table} TO pusula_app")
        op.execute(f"CREATE POLICY live_insert ON industrial.{table} FOR INSERT TO pusula_app WITH CHECK ({LIVE_PLANNER})")
    op.execute("GRANT UPDATE(name,city,category,channel,source,synced_at,source_version) ON industrial.suppliers TO pusula_app")
    op.execute(f"CREATE POLICY live_update ON industrial.suppliers FOR UPDATE TO pusula_app USING ({LIVE_PLANNER})")
    op.execute("""
        CREATE TABLE industrial.import_plans (
          organization_id uuid NOT NULL REFERENCES industrial.organizations,
          id varchar(100) NOT NULL, actor_id uuid NOT NULL,
          revision bigint NOT NULL, source text NOT NULL CHECK (source IN ('excel_csv','erp_live')),
          batch jsonb NOT NULL, next_cursor text, created_at timestamptz NOT NULL,
          expires_at timestamptz NOT NULL, applied_at timestamptz,
          PRIMARY KEY (organization_id,id)
        );
        CREATE TABLE industrial.erp_cursors (
          organization_id uuid NOT NULL REFERENCES industrial.organizations,
          id varchar(100) NOT NULL, cursor text NOT NULL, updated_at timestamptz NOT NULL,
          PRIMARY KEY (organization_id,id)
        )
    """)
    protect("import_plans", write=True, update="applied_at,batch")
    protect("erp_cursors", write=True)


def downgrade():
    require_empty(("import_plans", "erp_cursors"))
    op.execute("DROP TABLE industrial.import_plans, industrial.erp_cursors")
    op.execute("""
        ALTER TABLE industrial.erp_connections DROP CONSTRAINT erp_connections_id_check,
        ADD CONSTRAINT erp_connections_id_check CHECK (id IN ('synthetic','excel_csv'))
    """)
    op.execute("DROP POLICY live_update ON industrial.suppliers")
    op.execute("REVOKE UPDATE(name,city,category,channel,source,synced_at,source_version) ON industrial.suppliers FROM pusula_app")
    for table in ("suppliers", "purchase_records"):
        op.execute(f"DROP POLICY live_insert ON industrial.{table}")
        op.execute(f"REVOKE INSERT ON industrial.{table} FROM pusula_app")
    for table in PROVENANCE:
        op.execute(f"ALTER TABLE industrial.{table} DROP COLUMN source_version")

"""Independent buyer-initiated and curated opportunity requests."""

from alembic import op

revision = "0018_live_request_lanes"
down_revision = "0017_live_mail"
branch_labels = None
depends_on = None

TABLES = ("purchase_requests", "rfq_campaigns", "campaign_suppliers")
LIVE_PLANNER = """
  organization_id IN (
    SELECT i.organization_id FROM industrial.request_identity() i
    JOIN industrial.organizations o ON o.id=i.organization_id
    WHERE o.dataset='live' AND i.access_role='planner'
  )
"""


def upgrade():
    op.execute("""
        ALTER TABLE industrial.rfq_campaigns ADD COLUMN lane text NOT NULL DEFAULT 'search'
          CHECK (lane IN ('search','opportunity'))
    """)
    for table in TABLES:
        op.execute(f"GRANT INSERT ON industrial.{table} TO pusula_app")
        op.execute(f"""
          CREATE POLICY live_request_insert ON industrial.{table} FOR INSERT TO pusula_app WITH CHECK ({LIVE_PLANNER})
        """)


def downgrade():
    if op.get_bind().exec_driver_sql(
        "SELECT EXISTS (SELECT FROM industrial.rfq_campaigns WHERE lane='opportunity')"
    ).scalar_one():
        raise RuntimeError("Preserve live opportunity requests before downgrade")
    for table in TABLES:
        op.execute(f"DROP POLICY live_request_insert ON industrial.{table}")
        op.execute(f"REVOKE INSERT ON industrial.{table} FROM pusula_app")
    op.execute("ALTER TABLE industrial.rfq_campaigns DROP COLUMN lane")

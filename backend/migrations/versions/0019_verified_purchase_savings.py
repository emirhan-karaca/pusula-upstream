"""One verified cost comparison per actual purchase record."""

from alembic import op
from migrations.tenant_policies import protect, require_empty

revision = "0019_verified_purchase_savings"
down_revision = "0018_live_request_lanes"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE industrial.purchase_savings (
          organization_id uuid NOT NULL,
          id varchar(100) NOT NULL,
          baseline_id varchar(100) NOT NULL,
          old_cost numeric(16,2) NOT NULL,
          actual_cost numeric(16,2) NOT NULL,
          freight numeric(16,2) NOT NULL,
          approved_by uuid NOT NULL,
          approved_at timestamptz NOT NULL,
          PRIMARY KEY(organization_id,id),
          FOREIGN KEY(organization_id,id) REFERENCES industrial.purchase_records(organization_id,id),
          FOREIGN KEY(organization_id,baseline_id) REFERENCES industrial.purchase_records(organization_id,id),
          FOREIGN KEY(organization_id,approved_by) REFERENCES industrial.memberships(organization_id,user_id)
        )
    """)
    protect("purchase_savings", write=True, update=False)


def downgrade():
    require_empty(("purchase_savings",))
    op.execute("DROP TABLE industrial.purchase_savings")

"""Revision-bound synthetic conversations, evidence and private simulator."""

from pathlib import Path

from alembic import op
from migrations.tenant_policies import require_empty

revision = "0005_supplier_outreach"
down_revision = "0004_supplier_discovery"
branch_labels = None
depends_on = None


def script(name: str) -> None:
    path = Path(__file__).with_name("outreach_v1") / (name + ".sql")
    op.get_bind().exec_driver_sql(
        path.read_text(encoding="utf-8"), execution_options={"no_parameters": True}
    )


def upgrade() -> None:
    for name in ("schema", "policy", "transport", "conversation", "gateway", "review"):
        script(name)


def downgrade() -> None:
    require_empty(("rfq_campaigns", "suppliers"))
    script("rollback")

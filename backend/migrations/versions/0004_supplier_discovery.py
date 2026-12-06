"""Scoped catalog discovery with a separately approved policy."""

from pathlib import Path

from alembic import op
from migrations.tenant_policies import require_empty

revision = "0004_supplier_discovery"
down_revision = "0003_orchestration"
branch_labels = None
depends_on = None


def script(name: str) -> None:
    path = Path(__file__).with_name("discovery_v1") / (name + ".sql")
    op.get_bind().exec_driver_sql(
        path.read_text(encoding="utf-8"), execution_options={"no_parameters": True}
    )


def upgrade() -> None:
    script("schema")
    script("approval")
    script("discover")


def downgrade() -> None:
    require_empty(("rfq_campaigns", "materials", "suppliers"))
    script("rollback")

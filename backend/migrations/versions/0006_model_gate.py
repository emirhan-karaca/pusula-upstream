"""Operator-approved, source-bound model calls. No grants or budgets are seeded."""

from pathlib import Path

from alembic import op

revision = "0006_model_gate"
down_revision = "0005_supplier_outreach"
branch_labels = None
depends_on = None


def script(name: str) -> None:
    path = Path(__file__).with_name("model_v1") / (name + ".sql")
    op.get_bind().exec_driver_sql(
        path.read_text(encoding="utf-8"), execution_options={"no_parameters": True}
    )


def upgrade() -> None:
    script("schema")
    script("gate")


def downgrade() -> None:
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS (SELECT FROM model_gate.permits) OR EXISTS (SELECT FROM model_gate.limits)"
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Restore the pre-migration backup separately to preserve approved spending records"
        )
    script("rollback")

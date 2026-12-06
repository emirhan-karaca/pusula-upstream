"""Attach bounded model observations to the delivered source and request review."""

from pathlib import Path

from alembic import op

revision = "0007_model_evidence"
down_revision = "0006_model_gate"
branch_labels = None
depends_on = None


def upgrade() -> None:
    path = Path(__file__).with_name("model_v1") / "publish.sql"
    op.get_bind().exec_driver_sql(
        path.read_text(encoding="utf8"), execution_options={"no_parameters": True}
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION procurement.recover_model(uuid,uuid,bigint,text)")
    op.execute("DROP FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb)")

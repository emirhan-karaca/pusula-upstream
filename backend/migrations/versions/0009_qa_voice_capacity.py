"""Grant extended, fully reserved audio capacity only in local QA."""

from pathlib import Path

from alembic import op

revision = "0009_qa_voice_capacity"
down_revision = "0008_model_contract"
branch_labels = None
depends_on = None

SQL = Path(__file__).with_name("model_v1")


def upgrade() -> None:
    op.execute("""ALTER TABLE model_gate.permits ADD COLUMN audio_limit_seconds integer NOT NULL DEFAULT 3
        CHECK (audio_limit_seconds=3 OR (audio_limit_seconds=60 AND operation='voice'))""")
    op.get_bind().exec_driver_sql(
        (SQL / "voice_capacity.sql").read_text("utf8"),
        execution_options={"no_parameters": True},
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS (SELECT FROM model_gate.permits WHERE audio_limit_seconds=60)"
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Keep extended QA audio permits and their audit history before downgrading"
        )
    old, _ = (
        (SQL / "gate.sql")
        .read_text("utf8")
        .split("CREATE FUNCTION procurement.settle_model", 1)
    )
    op.get_bind().exec_driver_sql(
        old.replace(
            "CREATE FUNCTION procurement.reserve_model",
            "CREATE OR REPLACE FUNCTION procurement.reserve_model",
            1,
        ),
        execution_options={"no_parameters": True},
    )
    op.execute("ALTER TABLE model_gate.permits DROP COLUMN audio_limit_seconds")

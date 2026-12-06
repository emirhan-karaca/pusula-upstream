"""Bind a QA transcription model to the permit and its budget ledger."""

from pathlib import Path

from alembic import op

revision = "0010_qa_whisper"
down_revision = "0009_qa_voice_capacity"
branch_labels = None
depends_on = None

SQL = Path(__file__).with_name("model_v1")


def run(statement: str) -> None:
    op.get_bind().exec_driver_sql(statement, execution_options={"no_parameters": True})


def upgrade() -> None:
    op.execute("""ALTER TABLE model_gate.permits ADD COLUMN voice_model text
        CHECK (voice_model IS NULL OR (operation='voice' AND audio_limit_seconds=60
                                      AND voice_model='openai/whisper-large-v3'))""")
    run((SQL / "qa_whisper.sql").read_text("utf8"))


def downgrade() -> None:
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS (SELECT FROM model_gate.permits WHERE voice_model IS NOT NULL)"
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Preserve Whisper permit and usage history before downgrading"
        )
    run((SQL / "voice_capacity.sql").read_text("utf8"))
    settle = (
        (SQL / "gate.sql")
        .read_text("utf8")
        .split("CREATE FUNCTION procurement.settle_model", 1)[1]
    )
    run(
        "CREATE OR REPLACE FUNCTION procurement.settle_model"
        + settle.split("REVOKE ALL ON FUNCTION", 1)[0]
    )
    op.execute("ALTER TABLE model_gate.permits DROP COLUMN voice_model")

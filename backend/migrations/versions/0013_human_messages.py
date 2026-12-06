"""Keep structured quote facts out of the human conversation transcript."""

from pathlib import Path

from alembic import op

revision = "0013_human_messages"
down_revision = "0012_review_takeover"
branch_labels = None
depends_on = None


def _function(source: str, signature: str, next_marker: str) -> str:
    start = source.index(signature)
    end = source.index(next_marker, start)
    return source[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


def upgrade() -> None:
    sql = Path(__file__).with_name("human_messages.sql").read_text("utf8")
    op.get_bind().exec_driver_sql(sql, execution_options={"no_parameters": True})


def downgrade() -> None:
    source = (
        Path(__file__).with_name("outreach_v1").joinpath("transport.sql").read_text("utf8")
    )
    reply = _function(
        source,
        "CREATE FUNCTION supplier_sim.reply",
        "REVOKE ALL ON FUNCTION supplier_sim.delay",
    )
    send = _function(
        source,
        "CREATE FUNCTION procurement.send_template",
        "CREATE FUNCTION procurement.receive_reply",
    )
    op.get_bind().exec_driver_sql(
        reply + "\n" + send,
        execution_options={"no_parameters": True},
    )

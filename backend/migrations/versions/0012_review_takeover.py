"""Assign a handed-off conversation to the authenticated planner."""

from pathlib import Path

from alembic import op

revision = "0012_review_takeover"
down_revision = "0011_procurement_decisions"
branch_labels = None
depends_on = None


def _restore_review_function():
    previous = (
        Path(__file__).with_name("outreach_v1").joinpath("review.sql").read_text("utf8")
    )
    function = previous[
        previous.index("CREATE FUNCTION") : previous.index("ALTER FUNCTION")
    ]
    op.get_bind().exec_driver_sql(
        function.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1),
        execution_options={"no_parameters": True},
    )


def upgrade():
    op.execute(
        "ALTER TABLE procurement.handoffs DROP CONSTRAINT handoffs_resolution_check, "
        "ADD CHECK(resolution IN ('closed','new_approval','taken_over'))"
    )
    sql = Path(__file__).with_name("takeover.sql").read_text("utf8")
    op.get_bind().exec_driver_sql(sql, execution_options={"no_parameters": True})


def downgrade():
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS(SELECT FROM procurement.handoffs WHERE resolution='taken_over')"
        )
        .scalar_one()
    ):
        raise RuntimeError("Preserve assigned review records before downgrade")
    _restore_review_function()
    op.execute(
        "ALTER TABLE procurement.handoffs DROP CONSTRAINT handoffs_resolution_check, "
        "ADD CHECK(resolution IN ('closed','new_approval'))"
    )

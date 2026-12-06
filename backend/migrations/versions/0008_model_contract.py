"""Separate post-call audit, quote observations and follow-up decisions."""

from pathlib import Path

from alembic import op

revision = "0008_model_contract"
down_revision = "0007_model_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    path = Path(__file__).with_name("model_v1") / "contract.sql"
    op.get_bind().exec_driver_sql(
        path.read_text(encoding="utf8"), execution_options={"no_parameters": True}
    )


def downgrade() -> None:
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS (SELECT FROM model_gate.calls WHERE response_body IS NOT NULL)"
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Preserve audited responses before restoring a pre-migration snapshot"
        )
    op.execute("DROP FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb)")
    op.execute(
        "ALTER FUNCTION procurement.publish_model_observation(uuid,uuid,bigint,jsonb) RENAME TO publish_model"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb) TO pusula_job_api"
    )
    op.execute("DROP FUNCTION procurement.model_followup(procurement.tasks,jsonb)")
    op.execute("DROP FUNCTION procurement.audit_model_response(uuid,bytea)")
    op.execute("ALTER TABLE model_gate.calls DROP COLUMN response_body")

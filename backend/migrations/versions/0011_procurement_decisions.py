"""Persist evidence-based human review and draft-only purchasing decisions."""

from pathlib import Path

from alembic import op

from migrations.tenant_policies import protect

revision = "0011_procurement_decisions"
down_revision = "0010_qa_whisper"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = Path(__file__).with_name("decisions.sql").read_text("utf8")
    op.get_bind().exec_driver_sql(sql, execution_options={"no_parameters": True})
    protect("offer_reviews")


def downgrade() -> None:
    if (
        op.get_bind()
        .exec_driver_sql(
            "SELECT EXISTS(SELECT FROM industrial.offer_reviews) OR EXISTS(SELECT FROM industrial.purchase_drafts WHERE campaign_id IS NOT NULL)"
        )
        .scalar_one()
    ):
        raise RuntimeError(
            "Preserve review and purchase draft records before downgrading"
        )
    op.execute(
        "DROP FUNCTION procurement.make_decision_draft(text,text,text,int,uuid,jsonb)"
    )
    op.execute(
        "DROP FUNCTION procurement.record_offer_review(text,text,text,int,uuid,jsonb,text)"
    )
    op.execute("DROP FUNCTION procurement.decision_lock(text)")
    op.execute("DROP POLICY decision_app ON industrial.purchase_drafts")
    op.execute(
        "REVOKE SELECT,INSERT ON industrial.purchase_drafts FROM pusula_dispatch"
    )
    op.execute("DROP INDEX industrial.purchase_drafts_campaign")
    op.execute("""ALTER TABLE industrial.purchase_drafts DROP CONSTRAINT purchase_drafts_amounts_check,
        DROP CONSTRAINT purchase_drafts_decision_scope, DROP COLUMN campaign_id, DROP COLUMN approved_by,
        DROP COLUMN decision_snapshot, DROP COLUMN discount_amount,
        ADD CONSTRAINT purchase_drafts_check CHECK
        (quantity>0 AND unit_price>=0 AND freight>=0 AND tax>=0 AND total=round(quantity*unit_price,2)+freight+tax)""")
    op.drop_table("offer_reviews", schema="industrial")

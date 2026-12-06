"""Require a supplier reply and suppress repeated follow-up questions."""

from pathlib import Path

from alembic import op

revision = "0014_outreach_followup_guard"
down_revision = "0013_human_messages"
branch_labels = None
depends_on = None

_FOLLOWUP_BRANCH = (
    " ELSE RAISE EXCEPTION 'invalid_send_state'; END IF;\n"
    " INSERT INTO industrial.messages"
)

_GUARD = """
 -- The caller holds the conversation row lock. Inspect only this conversation.
 IF j.kind='request_missing_information' THEN
   SELECT m.id INTO msg FROM industrial.messages m
   WHERE (m.organization_id,m.conversation_id)=(j.organization_id,t.id)
     AND m.sender='supplier'
     AND NOT EXISTS (
       SELECT FROM industrial.messages b
       WHERE (b.organization_id,b.conversation_id)=(m.organization_id,m.conversation_id)
         AND b.sender='buyer' AND b.created_at>=m.created_at
     )
   ORDER BY m.created_at DESC,m.id DESC LIMIT 1;
   IF NOT FOUND OR EXISTS (
     SELECT FROM industrial.messages m
     WHERE (m.organization_id,m.conversation_id)=(j.organization_id,t.id)
       AND m.sender='buyer' AND m.body=prompt
   ) THEN
     PERFORM procurement.handoff(j,'critical_info_missing',msg);
     RETURN;
   END IF;
 END IF;
"""


def _previous_sql() -> tuple[str, str]:
    source = Path(__file__).with_name("human_messages.sql").read_text("utf8")
    split = source.index("CREATE OR REPLACE FUNCTION procurement.send_template")
    return source[:split], source[split:]


def upgrade() -> None:
    reply, previous = _previous_sql()
    if previous.count(_FOLLOWUP_BRANCH) != 1:
        raise RuntimeError("Unexpected prior send_template definition")
    guarded = _FOLLOWUP_BRANCH.replace("\n INSERT", "\n" + _GUARD + " INSERT")
    # Force text extraction before concatenation in the existing reply template.
    for field in ("offered", "unitPrice", "paymentDays"):
        reply = reply.replace(f"facts->>'{field}'||", f"(facts->>'{field}')||")
    op.get_bind().exec_driver_sql(reply, execution_options={"no_parameters": True})
    op.get_bind().exec_driver_sql(
        previous.replace(_FOLLOWUP_BRANCH, guarded), execution_options={"no_parameters": True}
    )


def downgrade() -> None:
    reply, send = _previous_sql()
    op.get_bind().exec_driver_sql(reply + send, execution_options={"no_parameters": True})

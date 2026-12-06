"""Distinguish customer organizations and authenticate their own accounts."""

from alembic import op

from migrations.auth_sql import AUTH_SQL

revision = "0015_live_pilot_accounts"
down_revision = "0014_outreach_followup_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE industrial.organizations ADD COLUMN dataset text NOT NULL DEFAULT 'synthetic'
          CHECK (dataset IN ('synthetic', 'live'))
    """)
    signature = "industrial.issue_live_session(text,text,text)"
    issuer = AUTH_SQL[1].replace("issue_demo_session", "issue_live_session").replace(
        "AND u.demo AND m.active", "AND NOT u.demo AND m.active"
    )
    op.get_bind().exec_driver_sql(issuer, execution_options={"no_parameters": True})
    op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO pusula_app")


def downgrade() -> None:
    if op.get_bind().exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM industrial.organizations WHERE dataset = 'live')"
    ).scalar_one():
        raise RuntimeError("Preserve live organizations before downgrade")
    op.execute("DROP FUNCTION industrial.issue_live_session(text,text,text)")
    op.execute("ALTER TABLE industrial.organizations DROP COLUMN dataset")

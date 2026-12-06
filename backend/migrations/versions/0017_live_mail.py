"""Tenant-scoped authorized supplier addresses, correspondence and outbox."""

from alembic import op

from migrations.tenant_policies import protect, require_empty

revision = "0017_live_mail"
down_revision = "0016_data_gateway"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE industrial.live_mail_contacts (
          organization_id uuid NOT NULL, id varchar(100) NOT NULL, email varchar(254) NOT NULL,
          verified_at timestamptz NOT NULL,
          PRIMARY KEY(organization_id,id),
          FOREIGN KEY(organization_id,id) REFERENCES industrial.suppliers(organization_id,id)
        );
        CREATE TABLE industrial.live_mail_threads (
          organization_id uuid NOT NULL, id varchar(100) NOT NULL, campaign_id varchar(100) NOT NULL,
          supplier_id varchar(100) NOT NULL, recipient varchar(254) NOT NULL,
          approved_by uuid NOT NULL, deadline date NOT NULL,
          status text NOT NULL CHECK (status IN ('queued','waiting','review','closed','taken_over')),
          reason text, updated_at timestamptz NOT NULL,
          PRIMARY KEY(organization_id,id), UNIQUE(organization_id,campaign_id,supplier_id),
          FOREIGN KEY(organization_id,campaign_id) REFERENCES industrial.rfq_campaigns(organization_id,id),
          FOREIGN KEY(organization_id,supplier_id) REFERENCES industrial.suppliers(organization_id,id),
          FOREIGN KEY(organization_id,approved_by) REFERENCES industrial.memberships(organization_id,user_id)
        );
        CREATE TABLE industrial.live_mail_messages (
          organization_id uuid NOT NULL, id varchar(100) NOT NULL, thread_id varchar(100) NOT NULL,
          sender text NOT NULL CHECK (sender IN ('buyer','supplier')),
          state text NOT NULL CHECK (state IN ('queued','sending','sent','unknown','rejected','received')),
          message_id varchar(260) NOT NULL, parent_id varchar(260), question varchar(40),
          body text NOT NULL, subject varchar(150) NOT NULL, attempts integer NOT NULL DEFAULT 0,
          run_after timestamptz NOT NULL, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
          PRIMARY KEY(organization_id,id), UNIQUE(organization_id,message_id),
          UNIQUE(organization_id,thread_id,question),
          FOREIGN KEY(organization_id,thread_id) REFERENCES industrial.live_mail_threads(organization_id,id)
        );
        CREATE TABLE industrial.live_mail_attachments (
          organization_id uuid NOT NULL, id varchar(100) NOT NULL, message_id varchar(100) NOT NULL,
          filename varchar(160) NOT NULL, media_type varchar(120) NOT NULL, content bytea NOT NULL,
          PRIMARY KEY(organization_id,id),
          FOREIGN KEY(organization_id,message_id) REFERENCES industrial.live_mail_messages(organization_id,id)
        );
        CREATE TABLE industrial.live_mail_cursors (
          organization_id uuid NOT NULL REFERENCES industrial.organizations, id varchar(100) NOT NULL,
          cursor text NOT NULL,
          PRIMARY KEY(organization_id,id)
        );
        CREATE INDEX live_mail_due ON industrial.live_mail_messages(organization_id,run_after)
          WHERE state='queued'
    """)
    protect("live_mail_contacts")
    protect("live_mail_threads", write=True, update="status,reason,updated_at")
    protect("live_mail_messages", write=True, update="state,attempts,run_after,updated_at")
    protect("live_mail_attachments", write=True, update=False)
    protect("live_mail_cursors", write=True)


def downgrade():
    tables = ("live_mail_attachments", "live_mail_messages", "live_mail_threads", "live_mail_contacts", "live_mail_cursors")
    require_empty(tables)
    for table in tables:
        op.drop_table(table, schema="industrial")

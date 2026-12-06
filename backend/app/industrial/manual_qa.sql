-- Installed by the local QA launcher in an isolated QA database only.
DO $$ BEGIN
 IF current_database() !~ '^pusula_manual_qa_[a-f0-9]{12}$' THEN RAISE EXCEPTION 'qa_database_required'; END IF;
END $$;
CREATE SCHEMA manual_qa;
REVOKE ALL ON SCHEMA manual_qa FROM PUBLIC;
GRANT USAGE ON SCHEMA manual_qa TO pusula_app;

CREATE TABLE manual_qa.scope (
 organization_id uuid PRIMARY KEY, user_id uuid NOT NULL, campaign_id text NOT NULL,
 participant_id text NOT NULL, worker_oid oid NOT NULL,
 FOREIGN KEY (organization_id,user_id) REFERENCES industrial.memberships,
 FOREIGN KEY (organization_id,campaign_id) REFERENCES industrial.rfq_campaigns,
 FOREIGN KEY (organization_id,participant_id) REFERENCES industrial.campaign_suppliers
);
CREATE TABLE manual_qa.images (filename text PRIMARY KEY, digest bytea UNIQUE NOT NULL);
CREATE TABLE manual_qa.runs (
 id uuid PRIMARY KEY, organization_id uuid NOT NULL REFERENCES manual_qa.scope,
 actor_id uuid NOT NULL, task uuid NOT NULL UNIQUE REFERENCES procurement.tasks,
 message_id text NOT NULL, content_digest bytea NOT NULL,
 operation text NOT NULL CHECK(operation IN ('image','voice')),
 consent_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY (organization_id,message_id) REFERENCES industrial.messages,
 FOREIGN KEY (organization_id,actor_id) REFERENCES industrial.memberships
);
ALTER TABLE manual_qa.scope ENABLE ROW LEVEL SECURITY;
ALTER TABLE manual_qa.scope FORCE ROW LEVEL SECURITY;
ALTER TABLE manual_qa.runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE manual_qa.runs FORCE ROW LEVEL SECURITY;

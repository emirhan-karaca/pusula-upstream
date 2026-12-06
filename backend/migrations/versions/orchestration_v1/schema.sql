-- Cluster principals have no login. Individual worker logins only inherit the gateway.
DO $$
DECLARE r text;
BEGIN
  PERFORM pg_advisory_xact_lock(4817202466);
  FOREACH r IN ARRAY ARRAY['pusula_dispatch','pusula_job_api'] LOOP
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname=r) THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS',r);
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname=r AND
        (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR rolinherit))
       OR EXISTS (SELECT FROM pg_auth_members WHERE member=r::regrole)
       OR (r='pusula_dispatch' AND EXISTS (SELECT FROM pg_auth_members WHERE roleid=r::regrole)) THEN
      RAISE EXCEPTION 'Unsafe orchestration principal';
    END IF;
  END LOOP;
END $$;
CREATE SCHEMA procurement;
REVOKE ALL ON SCHEMA procurement FROM PUBLIC;
GRANT USAGE ON SCHEMA procurement TO pusula_dispatch,pusula_job_api,pusula_app;
GRANT USAGE ON SCHEMA industrial TO pusula_dispatch;

ALTER TABLE industrial.rfq_campaigns DROP CONSTRAINT rfq_campaigns_status_check,
  ADD COLUMN revision bigint NOT NULL DEFAULT 1 CHECK(revision>0),
  ADD COLUMN version bigint NOT NULL DEFAULT 1 CHECK(version>0),
  ADD CHECK(status IN ('draft','awaiting_approval','approved','running','paused',
      'reapproval_required','ready_for_evaluation','cancelled','failed','completed'));

CREATE TABLE procurement.worker_assignments (
  principal name PRIMARY KEY, organization_id uuid NOT NULL, campaign_id varchar(100) NOT NULL,
  database_oid oid NOT NULL, principal_oid oid NOT NULL,
  active boolean NOT NULL DEFAULT true,
  FOREIGN KEY (organization_id,campaign_id) REFERENCES industrial.rfq_campaigns
);
CREATE TABLE procurement.authorizations (
  organization_id uuid NOT NULL, campaign_id varchar(100) NOT NULL, revision bigint NOT NULL,
  approved_by uuid NOT NULL, parameters jsonb NOT NULL,
  tools text[] NOT NULL CHECK(tools=ARRAY['synthetic.review']),
  channels text[] NOT NULL CHECK(channels=ARRAY['internal']),
  shared_fields text[] NOT NULL CHECK(shared_fields <@ ARRAY['material','quantity','deadline'] AND cardinality(shared_fields)>0),
  max_tasks int NOT NULL CHECK(max_tasks BETWEEN 1 AND 30),
  max_messages int NOT NULL CHECK(max_messages=0),
  valid_from timestamptz NOT NULL, expires_at timestamptz NOT NULL,
  revoked_at timestamptz, revoke_reason text,
  policy_version int NOT NULL DEFAULT 1 CHECK(policy_version=1),
  PRIMARY KEY(organization_id,campaign_id,revision),
  FOREIGN KEY (organization_id,campaign_id) REFERENCES industrial.rfq_campaigns,
  FOREIGN KEY (organization_id,approved_by) REFERENCES industrial.memberships,
  CHECK(expires_at>valid_from AND expires_at<=valid_from+interval '24 hours')
);
CREATE TABLE procurement.tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), organization_id uuid NOT NULL,
  campaign_id varchar(100) NOT NULL, revision bigint NOT NULL, kind text NOT NULL CHECK(kind='synthetic.review'),
  state text NOT NULL CHECK(state IN ('queued','leased','succeeded','failed','cancelled')),
  priority smallint NOT NULL DEFAULT 0, attempts int NOT NULL DEFAULT 0,
  max_attempts int NOT NULL DEFAULT 3 CHECK(max_attempts BETWEEN 1 AND 3),
  run_after timestamptz NOT NULL DEFAULT clock_timestamp(), worker name, lease uuid, lease_until timestamptz,
  idempotency_key text NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  completed_at timestamptz, error_code text,
  UNIQUE(organization_id,campaign_id,revision,idempotency_key),
  FOREIGN KEY(organization_id,campaign_id,revision) REFERENCES procurement.authorizations,
  CHECK(attempts BETWEEN 0 AND max_attempts),
  CHECK((state='leased')=(lease IS NOT NULL AND lease_until IS NOT NULL AND worker IS NOT NULL))
);
CREATE INDEX tasks_due ON procurement.tasks(organization_id,campaign_id,state,run_after,priority DESC);
CREATE TABLE procurement.events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, organization_id uuid NOT NULL,
  campaign_id varchar(100) NOT NULL, revision bigint NOT NULL, version bigint NOT NULL,
  kind text NOT NULL, occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  message text NOT NULL, task_id uuid REFERENCES procurement.tasks, source text NOT NULL,
  FOREIGN KEY(organization_id,campaign_id) REFERENCES industrial.rfq_campaigns
);
CREATE INDEX campaign_cursor ON procurement.events(organization_id,campaign_id,id);
ALTER TABLE procurement.worker_assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement.worker_assignments FORCE ROW LEVEL SECURITY;

DROP TRIGGER close_outreach_threads ON industrial.rfq_campaigns;
DROP TRIGGER capture_catalog ON procurement.discovery_candidates;
DROP FUNCTION procurement.snapshot_catalog(),procurement.catalog_digest(uuid,text);
ALTER TABLE procurement.discovery_candidates DROP COLUMN catalog_digest;
DROP FUNCTION procurement.resolve_review(text,text,bigint,uuid,text);
DROP FUNCTION procurement.job_input(uuid,uuid,bigint),procurement.outreach_effect(uuid,uuid,bigint,text,jsonb),
 procurement.close_threads(),procurement.quote_amount(text),procurement.outreach_step(procurement.tasks,procurement.authorizations,jsonb),
 procurement.interpret(procurement.tasks,procurement.authorizations,industrial.conversations,jsonb),
 procurement.receive_reply(procurement.tasks,procurement.authorizations,industrial.conversations,text),
 procurement.send_template(procurement.tasks,procurement.authorizations,industrial.conversations,text),
 procurement.handoff(procurement.tasks,text,text),procurement.enqueue(procurement.tasks,procurement.authorizations,text,int,interval);
DROP FUNCTION procurement.claim();
ALTER FUNCTION procurement.claim_available() RENAME TO claim;
GRANT EXECUTE ON FUNCTION procurement.claim() TO pusula_job_api;
DROP FUNCTION procurement.workflow_plan(uuid,text,jsonb,jsonb),procurement.seed_jobs(uuid,text,bigint,jsonb);
ALTER FUNCTION procurement.discovery_plan(uuid,text,jsonb,jsonb) RENAME TO workflow_plan;
ALTER FUNCTION procurement.seed_discovery(uuid,text,bigint,jsonb) RENAME TO seed_jobs;
DROP FUNCTION supplier_sim.delay(uuid,text),supplier_sim.reply(uuid,text,int,text);
DROP TABLE supplier_sim.mailboxes;
DROP SCHEMA supplier_sim;
DROP TABLE procurement.handoffs,procurement.quote_versions,procurement.delivered_media;
DROP POLICY agent_scope ON industrial.conversations;
DROP POLICY agent_scope ON industrial.messages;
DROP POLICY agent_scope ON industrial.quotations;
REVOKE SELECT,INSERT ON industrial.conversations,industrial.messages,industrial.quotations FROM pusula_dispatch;
REVOKE UPDATE(status,updated_at,round,next_field,reason) ON industrial.conversations FROM pusula_dispatch;
REVOKE INSERT ON industrial.campaign_suppliers FROM pusula_dispatch;
ALTER TABLE procurement.tasks DROP COLUMN conversation_id,DROP CONSTRAINT tasks_kind_check,ADD CHECK(kind IN ('synthetic.review','discover_suppliers'));
DROP INDEX industrial.conversation_message_time;
ALTER TABLE industrial.messages DROP COLUMN raw,DROP COLUMN delivery_status;
ALTER TABLE industrial.conversations DROP COLUMN revision,DROP COLUMN round,DROP COLUMN next_field,DROP COLUMN reason,
 ALTER COLUMN status TYPE varchar(20), ADD UNIQUE(organization_id,participant_id);
ALTER TABLE procurement.authorizations DROP CONSTRAINT workflow_limits,
 ADD CONSTRAINT workflow_policy CHECK((policy_version=1 AND tools=ARRAY['synthetic.review']) OR (policy_version=2 AND tools=ARRAY['discover_suppliers'])),
 ADD CHECK(channels=ARRAY['internal']),ADD CHECK(shared_fields<@ARRAY['material','quantity','deadline'] AND cardinality(shared_fields)>0),
 ADD CHECK(max_tasks BETWEEN 1 AND 30), ADD CHECK(max_messages=0);

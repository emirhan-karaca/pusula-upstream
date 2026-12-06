CREATE SCHEMA supplier_sim;
REVOKE ALL ON SCHEMA supplier_sim FROM PUBLIC;
CREATE TABLE supplier_sim.mailboxes(
 organization_id uuid NOT NULL,supplier_id varchar(100) NOT NULL,behavior text NOT NULL,facts jsonb NOT NULL,
 image bytea,audio bytea,delay_ms integer NOT NULL CHECK(delay_ms BETWEEN 0 AND 2000),
 PRIMARY KEY(organization_id,supplier_id),FOREIGN KEY(organization_id,supplier_id) REFERENCES industrial.suppliers
);
ALTER TABLE supplier_sim.mailboxes ENABLE ROW LEVEL SECURITY;
ALTER TABLE supplier_sim.mailboxes FORCE ROW LEVEL SECURITY;
GRANT USAGE ON SCHEMA supplier_sim TO pusula_dispatch;
ALTER TABLE procurement.authorizations DROP CONSTRAINT workflow_policy,DROP CONSTRAINT authorizations_channels_check,
 DROP CONSTRAINT authorizations_shared_fields_check,DROP CONSTRAINT authorizations_max_tasks_check,DROP CONSTRAINT authorizations_max_messages_check,
 ADD CONSTRAINT workflow_limits CHECK(
 (policy_version IN (1,2) AND channels=ARRAY['internal'] AND shared_fields<@ARRAY['material','quantity','deadline']
   AND cardinality(shared_fields)>0 AND max_messages=0 AND max_tasks=1 AND
   ((policy_version=1 AND tools=ARRAY['synthetic.review']) OR (policy_version=2 AND tools=ARRAY['discover_suppliers'])))
 OR (policy_version=3 AND channels=ARRAY['synthetic'] AND tools=ARRAY['send_rfq','read_supplier_response','request_missing_information',
 'extract_quote','flag_technical_mismatch','request_human_review','complete_conversation']
 AND shared_fields<@ARRAY['material','quantity','deadline','specification','certificate','destination']
 AND shared_fields@>ARRAY['material','quantity','deadline'] AND max_messages BETWEEN 1 AND 120 AND max_tasks BETWEEN 1 AND 600));
ALTER TABLE industrial.conversations DROP CONSTRAINT conversations_organization_id_participant_id_key,
 ADD COLUMN revision bigint NOT NULL DEFAULT 0,ADD COLUMN round int NOT NULL DEFAULT 0 CHECK(round BETWEEN 0 AND 4),
 ADD COLUMN next_field text, ADD COLUMN reason text,ALTER COLUMN status TYPE varchar(32),
 ADD UNIQUE(organization_id,participant_id,revision);
ALTER TABLE industrial.messages ADD COLUMN raw jsonb,ADD COLUMN delivery_status text
 CHECK(delivery_status IN ('pending','acknowledged','unknown','reconciled'));
ALTER TABLE procurement.tasks ADD COLUMN conversation_id varchar(100),
 ADD FOREIGN KEY(organization_id,conversation_id) REFERENCES industrial.conversations,
 DROP CONSTRAINT tasks_kind_check, ADD CONSTRAINT tasks_kind_check CHECK(kind IN ('synthetic.review','discover_suppliers',
 'send_rfq','read_supplier_response','request_missing_information','extract_quote','flag_technical_mismatch','request_human_review','complete_conversation'));
CREATE TABLE procurement.delivered_media(
 organization_id uuid NOT NULL,campaign_id text NOT NULL,message_id varchar(100) NOT NULL,
 mime text NOT NULL CHECK(mime IN ('image/png','audio/wav')),content bytea NOT NULL,transcript text,
 PRIMARY KEY(organization_id,message_id), FOREIGN KEY(organization_id,message_id) REFERENCES industrial.messages,
 FOREIGN KEY(organization_id,campaign_id) REFERENCES industrial.rfq_campaigns
);
CREATE TABLE procurement.quote_versions(
 organization_id uuid NOT NULL,campaign_id text NOT NULL,conversation_id varchar(100) NOT NULL,
 version int NOT NULL, message_id varchar(100) NOT NULL,fields jsonb NOT NULL,
 total_try numeric(20,2),requested_quantity numeric(20,6) NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(organization_id,conversation_id,version), UNIQUE(organization_id,message_id),
 FOREIGN KEY(organization_id,message_id) REFERENCES industrial.messages,
 FOREIGN KEY(organization_id,conversation_id) REFERENCES industrial.conversations,
 FOREIGN KEY(organization_id,campaign_id) REFERENCES industrial.rfq_campaigns
);
CREATE TABLE procurement.handoffs(
 organization_id uuid NOT NULL,campaign_id text NOT NULL,conversation_id varchar(100) NOT NULL,
 reason text NOT NULL,message_id varchar(100),action text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(organization_id,conversation_id),FOREIGN KEY(organization_id,conversation_id) REFERENCES industrial.conversations,
 FOREIGN KEY(organization_id,message_id) REFERENCES industrial.messages,
 FOREIGN KEY(organization_id,campaign_id) REFERENCES industrial.rfq_campaigns
);
DO $$
DECLARE t text;
BEGIN
 FOREACH t IN ARRAY ARRAY['delivered_media','quote_versions','handoffs'] LOOP
 EXECUTE format('ALTER TABLE procurement.%I ENABLE ROW LEVEL SECURITY',t);
 EXECUTE format('ALTER TABLE procurement.%I FORCE ROW LEVEL SECURITY',t);
 EXECUTE format('CREATE POLICY data_scope ON procurement.%I TO pusula_dispatch USING(procurement.in_scope(organization_id,campaign_id)) WITH CHECK(procurement.in_scope(organization_id,campaign_id))',t);
 EXECUTE format('CREATE POLICY web_read ON procurement.%I FOR SELECT TO pusula_app USING(organization_id=(SELECT organization_id FROM industrial.request_identity()))',t);
 EXECUTE format('GRANT SELECT,INSERT ON procurement.%I TO pusula_dispatch',t);
 EXECUTE format('GRANT SELECT ON procurement.%I TO pusula_app',t);
 END LOOP;
END $$;
CREATE POLICY agent_scope ON industrial.conversations TO pusula_dispatch USING(EXISTS(
 SELECT FROM industrial.campaign_suppliers p WHERE (p.organization_id,p.id)=(conversations.organization_id,conversations.participant_id)));
CREATE POLICY agent_scope ON industrial.quotations TO pusula_dispatch USING(EXISTS(
 SELECT FROM industrial.campaign_suppliers p WHERE (p.organization_id,p.id)=(quotations.organization_id,quotations.participant_id)));
CREATE POLICY agent_scope ON industrial.messages TO pusula_dispatch USING(EXISTS(
 SELECT FROM industrial.conversations c WHERE (c.organization_id,c.id)=(messages.organization_id,messages.conversation_id)));
GRANT SELECT,INSERT ON industrial.conversations,industrial.messages,industrial.quotations TO pusula_dispatch;
GRANT UPDATE(status,updated_at,round,next_field,reason) ON industrial.conversations TO pusula_dispatch;
GRANT INSERT ON industrial.campaign_suppliers TO pusula_dispatch;
CREATE INDEX conversation_message_time ON industrial.messages(organization_id,conversation_id,created_at,id);

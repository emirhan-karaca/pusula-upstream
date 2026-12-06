ALTER TABLE manual_qa.runs DROP CONSTRAINT IF EXISTS runs_operation_check;
ALTER TABLE manual_qa.runs ADD CONSTRAINT runs_operation_check CHECK(operation IN ('image','voice','text'));
CREATE TABLE IF NOT EXISTS manual_qa.transcripts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), parent_id uuid NOT NULL REFERENCES manual_qa.runs,
 kind text NOT NULL CHECK(kind IN ('normalized','corrected')), content text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE manual_qa.transcripts ENABLE ROW LEVEL SECURITY;
ALTER TABLE manual_qa.transcripts FORCE ROW LEVEL SECURITY;
ALTER TABLE manual_qa.runs ADD COLUMN IF NOT EXISTS transcript_id uuid REFERENCES manual_qa.transcripts;
ALTER TABLE manual_qa.runs ADD COLUMN IF NOT EXISTS catalog_material_id text;
ALTER TABLE manual_qa.runs ADD COLUMN IF NOT EXISTS catalog_technical text;
INSERT INTO model_gate.limits(scope,usd,calls,slots)
VALUES('model/openai/whisper-large-v3',0.50,100,1) ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION manual_qa.record_catalog_match() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE code text:=NEW.model_analysis->'citedFields'->'code'->>'value';
 qualifier text:=NEW.model_analysis->'citedFields'->'codeQualifier'->>'value';
 match_id text; match_count int; catalog_suffix text;
BEGIN
 IF code IS NULL OR NOT EXISTS (SELECT FROM manual_qa.runs r WHERE r.operation='text'
    AND (r.organization_id,r.message_id)=(NEW.organization_id,NEW.id)) THEN RETURN NEW; END IF;
 SELECT count(*),min(x.id),min(nullif(trim(split_part(split_part(x.specification,' / ',2),',',1)),''))
 INTO match_count,match_id,catalog_suffix FROM industrial.materials x
 WHERE x.organization_id=NEW.organization_id
 AND upper(code) IN (upper(x.sku),upper(trim(split_part(x.specification,' / ',1))));
 IF match_count=1 THEN
   UPDATE manual_qa.runs SET catalog_material_id=match_id,
       catalog_technical=CASE WHEN catalog_suffix IS NULL THEN 'code_match'
       WHEN qualifier IS NULL THEN 'qualifier_review'
       WHEN upper(qualifier)=upper(catalog_suffix) THEN 'qualifier_match' ELSE 'qualifier_conflict' END
   WHERE (organization_id,message_id)=(NEW.organization_id,NEW.id);
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS manual_qa_catalog_match ON industrial.messages;
CREATE TRIGGER manual_qa_catalog_match AFTER UPDATE OF model_analysis ON industrial.messages
FOR EACH ROW EXECUTE FUNCTION manual_qa.record_catalog_match();

CREATE OR REPLACE FUNCTION manual_qa.save_transcript(parent uuid, version_kind text, contents text) RETURNS uuid
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 INSERT INTO manual_qa.transcripts(parent_id,kind,content)
 SELECT r.id,version_kind,contents FROM industrial.request_identity() a
 JOIN manual_qa.runs r ON (r.organization_id,r.actor_id)=(a.organization_id,a.user_id)
 JOIN industrial.messages m ON (m.organization_id,m.id)=(r.organization_id,r.message_id)
 WHERE r.id=parent AND r.operation='voice' AND a.access_role='planner'
 AND m.model_analysis->>'transcript' IS NOT NULL AND length(contents) BETWEEN 1 AND 12000
 RETURNING id
$$;

CREATE OR REPLACE FUNCTION manual_qa.submit(run_id uuid, modality text, body bytea, shown_digest bytea,
                                send_consent boolean, fictional_only boolean, selected_transcript uuid,
                                requested_stt text)
RETURNS TABLE(task_id uuid, is_new boolean)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor record; scope manual_qa.scope; run manual_qa.runs; task uuid:=gen_random_uuid();
 thread text:=gen_random_uuid()::text; source_id text:=gen_random_uuid()::text; version_no bigint;
 sha bytea; terms jsonb; stamp timestamptz:=clock_timestamp(); stt_override text;
BEGIN
 SELECT * INTO actor FROM industrial.request_identity();
 SELECT * INTO scope FROM manual_qa.scope WHERE (organization_id,user_id)=(actor.organization_id,actor.user_id) FOR UPDATE;
 IF NOT FOUND OR actor.access_role IS DISTINCT FROM 'planner' OR current_database() !~ '^pusula_manual_qa_[a-f0-9]{12}$' THEN RETURN; END IF;
 IF requested_stt IS NOT NULL AND (modality<>'voice' OR requested_stt NOT IN ('meta/muse-voice-transcribe-1.0','openai/whisper-large-v3')) THEN RETURN; END IF;
 stt_override:=nullif(requested_stt,'meta/muse-voice-transcribe-1.0');
 IF modality='text' THEN
   SELECT convert_to(v.content,'UTF8') INTO body FROM manual_qa.transcripts v
   JOIN manual_qa.runs parent ON parent.id=v.parent_id
   WHERE v.id=selected_transcript AND (parent.organization_id,parent.actor_id)=(scope.organization_id,scope.user_id);
   IF NOT FOUND THEN RETURN; END IF;
 ELSIF selected_transcript IS NOT NULL THEN RETURN; END IF;
 sha:=sha256(body);
 IF send_consent IS DISTINCT FROM true OR fictional_only IS DISTINCT FROM true OR sha IS DISTINCT FROM shown_digest
    OR length(body) NOT BETWEEN 1 AND (CASE modality WHEN 'voice' THEN 3145728 ELSE 1048576 END) OR modality NOT IN ('image','voice','text')
    OR (modality='image' AND NOT EXISTS(SELECT FROM manual_qa.images WHERE digest=sha))
    OR (modality='voice' AND (substring(body,1,4)<>convert_to('RIFF','UTF8')
         OR substring(body,9,4)<>convert_to('WAVE','UTF8')))
 THEN RETURN; END IF;
 SELECT * INTO run FROM manual_qa.runs WHERE id=run_id;
 IF FOUND THEN
   IF (run.organization_id,run.actor_id,run.content_digest,run.operation)=(scope.organization_id,scope.user_id,sha,modality)
      AND run.transcript_id IS NOT DISTINCT FROM selected_transcript
      AND EXISTS(SELECT FROM model_gate.permits p WHERE p.task=run.task AND p.voice_model IS NOT DISTINCT FROM stt_override)
   THEN RETURN QUERY SELECT run.task,false; END IF;
   RETURN;
 END IF;
 IF EXISTS (
    SELECT FROM manual_qa.runs r JOIN procurement.tasks t ON t.id=r.task
    WHERE r.organization_id=scope.organization_id AND ((t.state='queued' AND r.consent_at>stamp-interval '40 seconds')
          OR (t.state='leased' AND t.lease_until>stamp))
 ) THEN RETURN; END IF;

 UPDATE industrial.rfq_campaigns SET revision=revision+1,version=version+1,status='running'
 WHERE (organization_id,id)=(scope.organization_id,scope.campaign_id) RETURNING revision INTO STRICT version_no;
 terms:=procurement.parameters(scope.organization_id,scope.campaign_id)
   || jsonb_build_object('concurrency',1,'maxFollowups',0,'recipients',ARRAY['A']);
 IF terms IS NULL THEN RAISE EXCEPTION 'qa_campaign_scope_invalid'; END IF;
 INSERT INTO procurement.authorizations(organization_id,campaign_id,revision,approved_by,parameters,
    tools,channels,shared_fields,max_tasks,max_messages,valid_from,expires_at,policy_version)
 VALUES(scope.organization_id,scope.campaign_id,version_no,scope.user_id,terms,
    ARRAY['send_rfq','read_supplier_response','request_missing_information','extract_quote',
          'flag_technical_mismatch','request_human_review','complete_conversation'],
    ARRAY['synthetic'],ARRAY['material','quantity','deadline'],1,1,stamp,stamp+interval '2 minutes',3);
 INSERT INTO industrial.conversations(organization_id,id,participant_id,status,updated_at,revision,round)
 VALUES(scope.organization_id,thread,scope.participant_id,'response_received',stamp,version_no,1);
 INSERT INTO industrial.messages(organization_id,id,conversation_id,sender,body,created_at,delivery_status)
 VALUES(scope.organization_id,source_id,thread,'supplier',CASE modality WHEN 'text' THEN convert_from(body,'UTF8') ELSE 'Yerel QA için kullanıcının onayladığı kaynak.' END,stamp,'acknowledged');
 IF modality<>'text' THEN
 INSERT INTO procurement.delivered_media(organization_id,campaign_id,message_id,mime,content)
 VALUES(scope.organization_id,scope.campaign_id,source_id,CASE modality WHEN 'image' THEN 'image/png' ELSE 'audio/wav' END,body);
 END IF;
 INSERT INTO procurement.tasks(id,organization_id,campaign_id,revision,kind,state,idempotency_key,conversation_id,max_attempts)
 VALUES(task,scope.organization_id,scope.campaign_id,version_no,'extract_quote','queued','qa:'||run_id,thread,1);
 INSERT INTO model_gate.sources VALUES(sha,modality) ON CONFLICT DO NOTHING;
 INSERT INTO model_gate.permits(task,principal_oid,organization_id,campaign_id,revision,message_id,digest,operation,expires_at,audio_limit_seconds,voice_model)
 VALUES(task,scope.worker_oid,scope.organization_id,scope.campaign_id,version_no,source_id,sha,modality,
        stamp+CASE modality WHEN 'voice' THEN interval '110 seconds' ELSE interval '45 seconds' END,
        CASE modality WHEN 'voice' THEN 60 ELSE 3 END,stt_override);
 INSERT INTO manual_qa.runs(id,organization_id,actor_id,task,message_id,content_digest,operation,consent_at,transcript_id)
 VALUES(run_id,scope.organization_id,scope.user_id,task,source_id,sha,modality,stamp,selected_transcript);
 RETURN QUERY SELECT task,true;
END $$;

CREATE OR REPLACE FUNCTION manual_qa.result(run_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object(
   'id',r.id,'consented_at',r.consent_at,'source_sha256',encode(r.content_digest,'hex'),'operation',r.operation,
   'source_message',r.message_id,'conversation_status',v.status,'task_state',t.state,
   'stt_model',CASE WHEN r.operation='voice' THEN coalesce(p.voice_model,'meta/muse-voice-transcribe-1.0') END,
   'review_required',h.message_id IS NOT NULL,'ledger_status',c.status,'actual_usd',c.actual,'reserved_usd',c.reserved,
   'transcript_id',r.transcript_id,
   'catalog_match',r.catalog_material_id,
   'catalog_technical_review',r.catalog_technical,
   'versions',(SELECT coalesce(jsonb_agg(jsonb_build_object('id',z.id,'kind',z.kind,'text',z.content,
      'sha256',encode(sha256(convert_to(z.content,'UTF8')),'hex')) ORDER BY z.created_at),'[]'::jsonb)
      FROM manual_qa.transcripts z WHERE z.parent_id=r.id),
   'analysis', m.model_analysis - ARRAY['raw','providerResponse'])
 FROM industrial.request_identity() a
 JOIN manual_qa.runs r ON (r.organization_id,r.actor_id)=(a.organization_id,a.user_id)
 JOIN industrial.messages m ON (m.organization_id,m.id)=(r.organization_id,r.message_id)
 JOIN industrial.conversations v ON (v.organization_id,v.id)=(m.organization_id,m.conversation_id)
 JOIN procurement.tasks t ON t.id=r.task
 JOIN model_gate.permits p ON p.task=r.task
 LEFT JOIN model_gate.calls c ON c.task=r.task
 LEFT JOIN procurement.handoffs h ON (h.organization_id,h.message_id)=(r.organization_id,r.message_id)
 WHERE r.id=run_id AND a.access_role='planner'
$$;

CREATE OR REPLACE FUNCTION manual_qa.media(run_id uuid) RETURNS TABLE(mime text, content bytea)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT d.mime,d.content FROM industrial.request_identity() a
 JOIN manual_qa.runs r ON (r.organization_id,r.actor_id)=(a.organization_id,a.user_id)
 JOIN procurement.delivered_media d ON (d.organization_id,d.message_id)=(r.organization_id,r.message_id)
 WHERE r.id=run_id AND a.access_role='planner'
$$;

CREATE OR REPLACE FUNCTION manual_qa.available() RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('limit',l.usd,'used_or_reserved',
  (SELECT coalesce(sum(coalesce(c.actual,c.reserved)),0) FROM model_gate.calls c WHERE 'project'=ANY(c.scopes)))
 FROM industrial.request_identity() a
 JOIN manual_qa.scope q ON (q.organization_id,q.user_id)=(a.organization_id,a.user_id)
 JOIN model_gate.limits l ON l.scope='project' WHERE a.access_role='planner'
$$;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA manual_qa FROM PUBLIC;
GRANT EXECUTE ON FUNCTION manual_qa.submit(uuid,text,bytea,bytea,boolean,boolean,uuid,text), manual_qa.save_transcript(uuid,text,text),
 manual_qa.result(uuid),manual_qa.media(uuid),manual_qa.available() TO pusula_app;

-- Only the assigned QA worker can extend its current, still-authorized voice lease.
CREATE OR REPLACE FUNCTION manual_qa.extend_voice_lease(job uuid, token uuid, rev bigint) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE t procurement.tasks; permission model_gate.permits; grant_row procurement.authorizations;
BEGIN
 IF current_database() !~ '^pusula_manual_qa_[a-f0-9]{12}$' THEN RETURN false; END IF;
 t:=procurement.checked_task(job,token,rev);
 IF t.id IS NULL THEN RETURN false; END IF;
 SELECT p.* INTO permission FROM model_gate.permits p JOIN manual_qa.runs r ON r.task=p.task
 WHERE p.task=job AND p.operation='voice' AND p.audio_limit_seconds=60
   AND (p.organization_id,p.campaign_id,p.revision)=(t.organization_id,t.campaign_id,rev)
   AND p.principal_oid=session_user::regrole::oid AND p.expires_at>clock_timestamp();
 IF NOT FOUND THEN RETURN false; END IF;
 grant_row:=procurement.active_grant(t.organization_id,t.campaign_id,rev);
 IF grant_row.approved_by IS NULL THEN RETURN false; END IF;
 UPDATE procurement.tasks SET lease_until=least(clock_timestamp()+interval '95 seconds',
        permission.expires_at,grant_row.expires_at) WHERE id=job;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION manual_qa.extend_voice_lease(uuid,uuid,bigint) FROM PUBLIC,pusula_app;
GRANT USAGE ON SCHEMA manual_qa TO pusula_job_api;
GRANT EXECUTE ON FUNCTION manual_qa.extend_voice_lease(uuid,uuid,bigint) TO pusula_job_api;

DROP FUNCTION IF EXISTS manual_qa.submit(uuid,text,bytea,bytea,boolean,boolean);
DROP FUNCTION IF EXISTS manual_qa.submit(uuid,text,bytea,bytea,boolean,boolean,uuid);
CREATE OR REPLACE FUNCTION manual_qa.is_voice_text(job uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM manual_qa.runs r JOIN model_gate.permits p ON p.task=r.task
   WHERE r.task=job AND r.transcript_id IS NOT NULL AND p.operation='text'
   AND p.principal_oid=session_user::regrole::oid)
$$;
REVOKE ALL ON FUNCTION manual_qa.is_voice_text(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION manual_qa.is_voice_text(uuid) TO pusula_job_api;

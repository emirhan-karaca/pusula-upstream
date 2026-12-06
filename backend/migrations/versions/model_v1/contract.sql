ALTER TABLE model_gate.calls ADD COLUMN response_body bytea
 CHECK (octet_length(response_body) <= 131072);

-- Audit follows a billable reservation. Cancellation prevents publication, while the
-- operator still needs the exact received response for reconciliation and diagnostics.
CREATE FUNCTION procurement.audit_model_response(job uuid, body bytea) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 UPDATE model_gate.calls c SET response_body=body
 FROM model_gate.permits p
 WHERE c.task=job AND p.task=c.task AND p.principal_oid=session_user::regrole::oid
 AND c.response_body IS NULL AND body IS NOT NULL
$$;
REVOKE ALL ON FUNCTION procurement.audit_model_response(uuid,bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.audit_model_response(uuid,bytea) TO pusula_job_api;

CREATE FUNCTION procurement.model_followup(j procurement.tasks, observation jsonb) RETURNS text
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE a procurement.authorizations; t industrial.conversations; fields jsonb:=observation->'fields'; n int;
BEGIN
 a:=procurement.active_grant(j.organization_id,j.campaign_id,j.revision);
 IF a.approved_by IS NULL OR a.policy_version<>3 OR NOT ('request_missing_information'=ANY(a.tools))
  OR NOT ('synthetic'=ANY(a.channels)) THEN RETURN NULL; END IF;
 SELECT * INTO t FROM industrial.conversations
 WHERE (organization_id,id,revision)=(j.organization_id,j.conversation_id,j.revision);
 IF NOT FOUND OR t.status<>'response_received' OR t.round>(a.parameters->>'maxFollowups')::int
  OR observation->>'finance'='conflicting'
  OR observation->>'proposedAction' IN ('flag_technical_mismatch','request_human_review')
  OR (fields->>'code' IS NOT NULL AND fields->>'code' IS DISTINCT FROM a.parameters->'technical'->>'code')
  OR (fields->>'currency' IS NOT NULL AND fields->>'currency'<>'TRY')
  OR (fields->>'delivery')::date>(a.parameters->>'deadline')::date
  OR fields->>'stock'='unavailable' THEN RETURN NULL; END IF;

 SELECT count(*) INTO n FROM industrial.messages m JOIN industrial.conversations v
 ON (m.organization_id,m.conversation_id)=(v.organization_id,v.id)
 JOIN industrial.campaign_suppliers s ON (v.organization_id,v.participant_id)=(s.organization_id,s.id)
 WHERE (s.organization_id,s.campaign_id,v.revision)=(j.organization_id,j.campaign_id,j.revision)
 AND m.sender='buyer';
 IF n>=a.max_messages THEN RETURN NULL; END IF;

 -- Campaign quantities and termin dates determine which quote requirements apply.
 -- This returns a review suggestion, never enqueues or sends a message.
 RETURN (
  SELECT f FROM unnest(ARRAY['code','quantity','unit','priceUnit','unitPrice','currency',
                            'delivery','paymentDays','discountPct','freight','vatPct'])
  WITH ORDINALITY AS priority(f,position)
  WHERE fields->>f IS NULL
    AND (f NOT IN ('quantity','unit') OR a.parameters ? 'quantity')
    AND (f<>'delivery' OR a.parameters ? 'deadline')
  ORDER BY position LIMIT 1
 );
END $$;
REVOKE ALL ON FUNCTION procurement.model_followup(procurement.tasks,jsonb) FROM PUBLIC;

ALTER FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb) RENAME TO publish_model_observation;
REVOKE EXECUTE ON FUNCTION procurement.publish_model_observation(uuid,uuid,bigint,jsonb) FROM pusula_job_api;

CREATE FUNCTION procurement.publish_model(job uuid,token uuid,rev bigint,observation jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j procurement.tasks; p model_gate.permits; m industrial.messages;
 d procurement.delivered_media; bytes bytea; pending text;
BEGIN
 j:=procurement.checked_task(job,token,rev);
 IF j.id IS NULL THEN RETURN false; END IF;
 SELECT a.* INTO p FROM model_gate.permits a JOIN model_gate.calls b USING(task)
 WHERE a.task=job AND b.status IN ('unknown','settled') AND a.principal_oid=session_user::regrole::oid
 AND a.expires_at>clock_timestamp() AND (a.organization_id,a.campaign_id,a.revision)=(j.organization_id,j.campaign_id,rev);
 IF NOT FOUND THEN RETURN false; END IF;

 SELECT * INTO m FROM industrial.messages WHERE (organization_id,conversation_id)=(j.organization_id,j.conversation_id)
 AND sender='supplier' ORDER BY created_at DESC,id DESC LIMIT 1 FOR SHARE;
 IF m.id IS DISTINCT FROM p.message_id THEN RETURN false; END IF;
 SELECT * INTO d FROM procurement.delivered_media WHERE (organization_id,campaign_id,message_id)=(j.organization_id,j.campaign_id,m.id) FOR SHARE;
 bytes:=CASE WHEN p.operation='text' AND d.mime IS NULL THEN convert_to(m.body,'UTF8')
  WHEN (p.operation,d.mime) IN (('image','image/png'),('voice','audio/wav')) THEN d.content END;
 IF bytes IS NULL OR sha256(bytes)<>p.digest THEN RETURN false; END IF;

 IF p.operation IN ('image','text') THEN
   observation:=observation - ARRAY['action','missingField'];
   IF observation->>'status'='review' AND observation->'validSchema'='true'::jsonb THEN
     pending:=procurement.model_followup(j,observation);
     IF pending IS NOT NULL THEN
       observation:=observation||jsonb_build_object('action','request_missing_information','missingField',pending);
     END IF;
   END IF;
 END IF;
 RETURN procurement.publish_model_observation(job,token,rev,observation);
END $$;
REVOKE ALL ON FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb) TO pusula_job_api;

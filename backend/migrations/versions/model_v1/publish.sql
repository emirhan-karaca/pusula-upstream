CREATE FUNCTION procurement.publish_model(job uuid,token uuid,rev bigint,observation jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j procurement.tasks; p model_gate.permits; approver uuid;
BEGIN
 j:=procurement.checked_task(job,token,rev);
 SELECT a.* INTO p FROM model_gate.permits a JOIN model_gate.calls b USING(task)
 WHERE a.task=job AND b.status IN ('unknown','settled') AND a.principal_oid=session_user::regrole::oid AND a.expires_at>clock_timestamp() AND
 (a.organization_id,a.campaign_id,a.revision)=(j.organization_id,j.campaign_id,rev);
 IF NOT FOUND OR j.kind IS DISTINCT FROM 'extract_quote' THEN RETURN false; END IF;
 IF observation IS NULL OR jsonb_typeof(observation)<>'object' OR length(observation::text)>32000
 OR NOT (observation ?& ARRAY['status','origin','fields'])
 OR (observation->>'status') NOT IN ('review','failed') OR (observation->>'origin') NOT IN ('live','offline_test')
 OR jsonb_typeof(observation->'fields')<>'object'
 OR (observation->'fields') - ARRAY['code','description','specification','quantity','unit','priceUnit','unitPrice','currency','discountPct','vatPct','freight','subtotal','total','delivery','paymentDays','warranty','returns','validUntil','stock'] <> '{}'::jsonb
 THEN RAISE EXCEPTION 'invalid_observation'; END IF;
 UPDATE industrial.messages SET model_analysis=observation WHERE (organization_id,conversation_id,id)=(j.organization_id,j.conversation_id,p.message_id)
 AND sender='supplier' AND model_analysis IS NULL;
 IF NOT FOUND THEN RETURN false; END IF;
 SELECT approved_by INTO STRICT approver FROM procurement.authorizations WHERE (organization_id,campaign_id,revision)=(p.organization_id,p.campaign_id,rev);
 PERFORM procurement.handoff(j,'model_review',p.message_id);
 PERFORM procurement.finish_job(j,approver);
 PERFORM procurement.emit(p.organization_id,p.campaign_id,approver,'conversation.human_review_required','Model kaynağı uzman incelemesine alındı.','extract_quote',job);
 IF NOT EXISTS(SELECT FROM industrial.conversations v JOIN industrial.campaign_suppliers s ON (v.organization_id,v.participant_id)=(s.organization_id,s.id)
 WHERE (s.organization_id,s.campaign_id,v.revision)=(j.organization_id,j.campaign_id,rev)
 AND v.status NOT IN ('quote_ready','not_eligible','human_review_required','no_response','cancelled','failed')) THEN
 UPDATE industrial.rfq_campaigns SET status='ready_for_evaluation',version=version+1 WHERE (organization_id,id)=(p.organization_id,p.campaign_id);
 PERFORM procurement.emit(p.organization_id,p.campaign_id,approver,'campaign.ready_for_evaluation','Görüşmeler incelemeye hazır.','extract_quote',job);
 END IF; RETURN true;
END $$;
REVOKE ALL ON FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.publish_model(uuid,uuid,bigint,jsonb) TO pusula_job_api;

-- A replacement lease must not dispatch a second request after a process crash.
CREATE FUNCTION procurement.recover_model(job uuid,token uuid,rev bigint,origin text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j procurement.tasks;
BEGIN
 j:=procurement.checked_task(job,token,rev);
 IF j.id IS NULL OR origin NOT IN ('live','offline_test') OR NOT EXISTS(
   SELECT FROM model_gate.calls c JOIN model_gate.permits p USING(task)
   WHERE c.task=job AND c.dispatch_lease<>token AND p.principal_oid=session_user::regrole::oid
    AND p.expires_at>clock_timestamp() AND (p.organization_id,p.campaign_id,p.revision)=(j.organization_id,j.campaign_id,rev)
 ) THEN RETURN false; END IF;
 PERFORM procurement.settle_model(job,NULL,NULL,NULL);
 RETURN procurement.publish_model(job,token,rev,jsonb_build_object('origin',origin,'fields','{}'::jsonb,'status','failed'));
END $$;
REVOKE ALL ON FUNCTION procurement.recover_model(uuid,uuid,bigint,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.recover_model(uuid,uuid,bigint,text) TO pusula_job_api;

-- Assignment locks serialize deprovisioning even if a connection stays open.
CREATE FUNCTION procurement.lock_assignment() RETURNS TABLE(org uuid,campaign text)
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT organization_id,campaign_id::text FROM procurement.worker_assignments
 WHERE principal=session_user AND principal_oid=session_user::regrole::oid AND active
   AND database_oid=(SELECT oid FROM pg_database WHERE datname=current_database()) FOR SHARE
$$;
REVOKE ALL ON FUNCTION procurement.lock_assignment() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.lock_assignment() TO pusula_dispatch;

CREATE FUNCTION procurement.active_grant(o uuid,c text,rev bigint)
RETURNS procurement.authorizations LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE a procurement.authorizations;
BEGIN
 SELECT * INTO a FROM procurement.authorizations WHERE (organization_id,campaign_id,revision)=(o,c,rev);
 IF NOT FOUND OR a.revoked_at IS NOT NULL THEN RETURN NULL; END IF;
 IF NOT procurement.planner_valid(o,a.approved_by) OR clock_timestamp() NOT BETWEEN a.valid_from AND a.expires_at THEN
    UPDATE industrial.rfq_campaigns SET status='reapproval_required',version=version+1 WHERE (organization_id,id)=(o,c);
    PERFORM procurement.stop_tasks(o,c,a.approved_by,'authorization_invalid');
    PERFORM procurement.emit(o,c,a.approved_by,'campaign.reapproval_required','Yetki yenilemesi gerekiyor.','gateway');
    RETURN NULL;
 END IF;
 RETURN a;
END $$;

CREATE FUNCTION procurement.claim() RETURNS TABLE(task_id uuid, lease_id uuid, revision bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE scope record; r industrial.rfq_campaigns; a procurement.authorizations; j procurement.tasks;
BEGIN
 SELECT * INTO scope FROM procurement.lock_assignment();
 IF NOT FOUND THEN RETURN; END IF;
 SELECT * INTO r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(scope.org,scope.campaign) FOR UPDATE;
 IF r.status IS DISTINCT FROM 'running' THEN RETURN; END IF;
 a:=procurement.active_grant(scope.org,scope.campaign,r.revision);
 IF a.approved_by IS NULL THEN RETURN; END IF;
 SELECT * INTO j FROM procurement.tasks t WHERE (t.organization_id,t.campaign_id,t.revision)=(scope.org,scope.campaign,r.revision)
   AND ((state='queued' AND run_after<=clock_timestamp()) OR (state='leased' AND lease_until<=clock_timestamp()))
   ORDER BY priority DESC,run_after,id LIMIT 1 FOR UPDATE SKIP LOCKED;
 IF NOT FOUND THEN RETURN; END IF;
 IF j.attempts>=j.max_attempts THEN
   UPDATE procurement.tasks SET state='failed',error_code='attempts_exhausted',completed_at=clock_timestamp(),
     worker=NULL,lease=NULL,lease_until=NULL WHERE id=j.id;
   UPDATE industrial.rfq_campaigns SET status='failed',version=version+1 WHERE (organization_id,id)=(scope.org,scope.campaign);
   PERFORM procurement.emit(scope.org,scope.campaign,a.approved_by,'task.failed','Görevin deneme sınırına ulaşıldı.','lease',j.id);
   PERFORM procurement.emit(scope.org,scope.campaign,a.approved_by,'campaign.failed','Kampanya inceleme bekliyor.','lease',j.id);
   RETURN;
 END IF;
 UPDATE procurement.tasks SET state='leased',worker=session_user,lease=gen_random_uuid(),
    lease_until=least(clock_timestamp()+interval '30 seconds',a.expires_at),attempts=attempts+1
    WHERE id=j.id RETURNING * INTO j;
 PERFORM procurement.emit(scope.org,scope.campaign,a.approved_by,'task.leased','Sentetik görev sahiplenildi.','worker',j.id);
 RETURN QUERY SELECT j.id,j.lease,j.revision;
END $$;

-- The entire synthetic effect is a durable, transactional receipt. No external I/O.
CREATE FUNCTION procurement.perform_tool(job uuid,claim_id uuid,rev bigint,tool text,channel text,fields text[])
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE scope record; r industrial.rfq_campaigns; a procurement.authorizations;
 j procurement.tasks; receipt_id text:='effect:'||job::text;
BEGIN
 SELECT * INTO scope FROM procurement.lock_assignment();
 IF NOT FOUND THEN RETURN 'denied'; END IF;
 SELECT * INTO r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(scope.org,scope.campaign) FOR UPDATE;
 SELECT * INTO j FROM procurement.tasks WHERE id=job AND (organization_id,campaign_id,revision)=(scope.org,scope.campaign,rev) FOR UPDATE;
 IF NOT FOUND OR rev IS DISTINCT FROM r.revision OR r.status NOT IN ('running','ready_for_evaluation') THEN RETURN 'denied'; END IF;
 a:=procurement.active_grant(scope.org,scope.campaign,r.revision);
 IF a.approved_by IS NULL OR tool IS DISTINCT FROM j.kind OR NOT tool=ANY(a.tools)
   OR channel IS DISTINCT FROM 'internal' OR NOT channel=ANY(a.channels)
   OR fields IS NULL OR cardinality(fields)=0 OR array_position(fields,NULL) IS NOT NULL OR NOT fields <@ a.shared_fields
 THEN RETURN 'denied'; END IF;
 IF j.state='succeeded' AND EXISTS(SELECT FROM industrial.command_receipts WHERE (organization_id,id)=(scope.org,receipt_id)) THEN
   RETURN 'already_recorded';
 END IF;
 IF r.status<>'running' OR j.state<>'leased' OR j.lease IS DISTINCT FROM claim_id OR j.worker IS DISTINCT FROM session_user
   OR j.lease_until<=clock_timestamp() OR a.expires_at<=clock_timestamp() OR
   (SELECT count(*) FROM procurement.tasks t WHERE (t.organization_id,t.campaign_id,t.revision)=(scope.org,scope.campaign,rev)
     AND t.state='succeeded')>=a.max_tasks THEN RETURN 'denied'; END IF;
 UPDATE procurement.tasks SET state='succeeded',completed_at=clock_timestamp(),worker=NULL,lease=NULL,lease_until=NULL WHERE id=job;
 UPDATE industrial.rfq_campaigns SET status='ready_for_evaluation',version=version+1 WHERE (organization_id,id)=(scope.org,scope.campaign)
   RETURNING version INTO r.version;
 INSERT INTO industrial.command_receipts VALUES(scope.org,receipt_id,encode(sha256(convert_to(
    jsonb_build_array(job,rev,tool,channel,
      (SELECT jsonb_object_agg(f,a.parameters->f) FROM unnest(fields) f))::text,'UTF8')),'hex'),r.version,clock_timestamp());
 PERFORM procurement.emit(scope.org,scope.campaign,a.approved_by,'task.succeeded','Sentetik kapsam incelemesi kaydedildi.','synthetic.review',job);
 PERFORM procurement.emit(scope.org,scope.campaign,a.approved_by,'campaign.ready_for_evaluation','Kampanya değerlendirmeye hazır.','worker',job);
 RETURN 'recorded';
END $$;
ALTER FUNCTION procurement.claim() OWNER TO pusula_dispatch;
ALTER FUNCTION procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.active_grant(uuid,text,bigint),procurement.claim(),procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.active_grant(uuid,text,bigint) TO pusula_dispatch;
GRANT EXECUTE ON FUNCTION procurement.claim(),procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) TO pusula_job_api;

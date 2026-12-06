CREATE FUNCTION procurement.workflow_plan(o uuid,c text,p jsonb,b jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF b->>'action' IS DISTINCT FROM 'approve_discovery' THEN RAISE EXCEPTION 'unsupported_policy'; END IF;
 RETURN jsonb_build_object('version',2,'tools',ARRAY['discover_suppliers'],'channels',ARRAY['internal'],
  'fields',ARRAY['material'],'tasks',1,'messages',0,'parameters',p);
END $$;

CREATE FUNCTION procurement.seed_jobs(o uuid,c text,rev bigint,plan jsonb) RETURNS void
LANGUAGE sql SET search_path=pg_catalog AS $$
 INSERT INTO procurement.tasks(organization_id,campaign_id,revision,kind,state,idempotency_key)
 VALUES(o,c,rev,'discover_suppliers','queued','discover')
$$;
CREATE FUNCTION procurement.approve_workflow(c text,v bigint,k uuid,b jsonb) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE i record; r industrial.rfq_campaigns; p jsonb; plan jsonb; fp text; receipt industrial.command_receipts;
 at_time timestamptz; until_time timestamptz;
BEGIN
 SELECT * INTO i FROM industrial.request_identity();
 IF session_user<>'pusula_app' OR i.access_role IS DISTINCT FROM 'planner' OR NOT procurement.planner_valid(i.organization_id,i.user_id)
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='planner_required'; END IF;
 SELECT * INTO r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(i.organization_id,c) FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='P0002',MESSAGE='missing'; END IF;
 fp:=encode(sha256(convert_to(jsonb_build_array(c,v,i.user_id,b)::text,'UTF8')),'hex');
 SELECT * INTO receipt FROM industrial.command_receipts WHERE (organization_id,id)=(i.organization_id,'campaign:'||k);
 IF FOUND AND receipt.fingerprint=fp THEN RETURN receipt.revision; END IF;
 IF FOUND OR k IS NULL OR r.version IS DISTINCT FROM v OR r.status NOT IN ('awaiting_approval','reapproval_required')
 THEN RAISE EXCEPTION 'stale_version'; END IF;
 p:=procurement.parameters(i.organization_id,c);
 IF b->>'snapshot' IS DISTINCT FROM encode(sha256(convert_to(p::text,'UTF8')),'hex') THEN RAISE EXCEPTION 'stale_parameters'; END IF;
 plan:=procurement.workflow_plan(i.organization_id,c,p,b);
 at_time:=clock_timestamp(); until_time:=coalesce((b->>'expiresAt')::timestamptz,at_time+interval '1 hour');
 IF until_time<=at_time OR until_time>at_time+interval '24 hours' THEN RAISE EXCEPTION 'invalid_expiry'; END IF;
 UPDATE industrial.rfq_campaigns SET status='approved',revision=revision+1,version=version+1
   WHERE (organization_id,id)=(i.organization_id,c) RETURNING * INTO r;
 INSERT INTO procurement.authorizations(organization_id,campaign_id,revision,approved_by,parameters,tools,channels,
   shared_fields,max_tasks,max_messages,valid_from,expires_at,policy_version)
 VALUES(i.organization_id,c,r.revision,i.user_id,plan->'parameters',ARRAY(SELECT jsonb_array_elements_text(plan->'tools')),
   ARRAY(SELECT jsonb_array_elements_text(plan->'channels')),ARRAY(SELECT jsonb_array_elements_text(plan->'fields')),
   (plan->>'tasks')::int,(plan->>'messages')::int,at_time,until_time,(plan->>'version')::int);
 PERFORM procurement.seed_jobs(i.organization_id,c,r.revision,plan);
 PERFORM procurement.emit(i.organization_id,c,i.user_id,'campaign.approved','Görev kapsamı onaylandı.',b->>'action');
 INSERT INTO industrial.command_receipts VALUES(i.organization_id,'campaign:'||k,fp,r.version,at_time);
 RETURN r.version;
END $$;
ALTER FUNCTION procurement.approve_workflow(text,bigint,uuid,jsonb) OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.workflow_plan(uuid,text,jsonb,jsonb),procurement.seed_jobs(uuid,text,bigint,jsonb),
 procurement.approve_workflow(text,bigint,uuid,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.workflow_plan(uuid,text,jsonb,jsonb),procurement.seed_jobs(uuid,text,bigint,jsonb) TO pusula_dispatch;
GRANT EXECUTE ON FUNCTION procurement.approve_workflow(text,bigint,uuid,jsonb) TO pusula_app;

-- Internal shared gateway. Locks serialize scope invalidation, cancellation, quota and effect.
CREATE FUNCTION procurement.checked_task(job uuid,token uuid,rev bigint) RETURNS procurement.tasks
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE s record; r industrial.rfq_campaigns; a procurement.authorizations; j procurement.tasks;
BEGIN
 SELECT * INTO s FROM procurement.lock_assignment(); IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT * INTO r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(s.org,s.campaign) FOR UPDATE;
 IF r.revision IS DISTINCT FROM rev OR r.status<>'running' THEN RETURN NULL; END IF;
 a:=procurement.active_grant(s.org,s.campaign,rev);
 IF a.policy_version>=2 AND (a.parameters->'technical',a.parameters->'category') IS DISTINCT FROM
   ((procurement.parameters(s.org,s.campaign))->'technical',(procurement.parameters(s.org,s.campaign))->'category') THEN
   UPDATE industrial.rfq_campaigns SET status='reapproval_required',version=version+1 WHERE (organization_id,id)=(s.org,s.campaign);
   PERFORM procurement.stop_tasks(s.org,s.campaign,a.approved_by,'technical_scope_changed');
   PERFORM procurement.emit(s.org,s.campaign,a.approved_by,'campaign.reapproval_required','Teknik kapsam değişti.','catalog');
   RETURN NULL;
 END IF;
 SELECT * INTO j FROM procurement.tasks WHERE id=job AND (organization_id,campaign_id,revision)=(s.org,s.campaign,rev) FOR UPDATE;
 IF NOT FOUND OR a.approved_by IS NULL OR j.worker IS DISTINCT FROM session_user OR j.lease IS DISTINCT FROM token
   OR j.state<>'leased' OR j.lease_until<=clock_timestamp() OR NOT j.kind=ANY(a.tools)
   OR (SELECT count(*) FROM procurement.tasks t WHERE (t.organization_id,t.campaign_id,t.revision)=(s.org,s.campaign,rev)
        AND t.state='succeeded')>=a.max_tasks THEN RETURN NULL; END IF;
 RETURN j;
END $$;
CREATE FUNCTION procurement.finish_job(j procurement.tasks,u uuid) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 UPDATE procurement.tasks SET state='succeeded',completed_at=clock_timestamp(),worker=NULL,lease=NULL,lease_until=NULL WHERE id=j.id;
 INSERT INTO industrial.command_receipts VALUES(j.organization_id,'effect:'||j.id,encode(sha256(convert_to(j.idempotency_key,'UTF8')),'hex'),j.revision,clock_timestamp());
 PERFORM procurement.emit(j.organization_id,j.campaign_id,u,'task.succeeded','Görev sonucu kaydedildi.',j.kind,j.id);
END $$;
REVOKE ALL ON FUNCTION procurement.checked_task(uuid,uuid,bigint),procurement.finish_job(procurement.tasks,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.checked_task(uuid,uuid,bigint),procurement.finish_job(procurement.tasks,uuid) TO pusula_dispatch;

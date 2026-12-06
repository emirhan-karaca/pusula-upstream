CREATE FUNCTION procurement.parameters(o uuid,c text) RETURNS jsonb
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('material',p.material_id,'specification',m.specification,
  'certificate',p.required_certificate,'quantity',p.quantity,'deadline',p.deadline,
  'destination',p.destination,'suppliers',COALESCE((SELECT jsonb_agg(s.supplier_id ORDER BY s.supplier_id)
     FROM industrial.campaign_suppliers s WHERE (s.organization_id,s.campaign_id)=(o,c)),'[]'::jsonb),
  'confidence',f.result->'confidence','daily',f.result->'daily','suggested',f.result->'suggested')
 FROM industrial.rfq_campaigns r JOIN industrial.purchase_requests p ON (p.organization_id,p.id)=(o,r.request_id)
 JOIN industrial.materials m ON (m.organization_id,m.id)=(o,p.material_id)
 LEFT JOIN industrial.stock_forecasts f ON (f.organization_id,f.id)=(o,p.material_id)
 WHERE (r.organization_id,r.id)=(o,c)
$$;
REVOKE ALL ON FUNCTION procurement.parameters(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.parameters(uuid,text) TO pusula_app,pusula_dispatch;

CREATE FUNCTION procurement.emit(o uuid,c text,u uuid,k text,msg text,src text,job uuid DEFAULT NULL)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE e procurement.events;
BEGIN
 INSERT INTO procurement.events(organization_id,campaign_id,revision,version,kind,message,source,task_id)
 SELECT o,c,revision,version,k,msg,src,job FROM industrial.rfq_campaigns WHERE (organization_id,id)=(o,c)
 RETURNING * INTO STRICT e;
 INSERT INTO industrial.audit_logs(organization_id,id,actor_id,action,outcome,occurred_at,summary)
 VALUES(o,'campaign:'||e.id,u,'orchestration','success',e.occurred_at,
   jsonb_build_object('event',e.id,'campaign',c,'revision',e.revision,'version',e.version,'source',src,'kind',k,'task',job,'executor',session_user));
END $$;

CREATE FUNCTION procurement.stop_tasks(o uuid,c text,u uuid,reason text) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE j uuid;
BEGIN
 UPDATE procurement.authorizations SET revoked_at=clock_timestamp(), revoke_reason=reason
 WHERE (organization_id,campaign_id)=(o,c) AND revoked_at IS NULL;
 FOR j IN UPDATE procurement.tasks SET state='cancelled',lease=NULL,lease_until=NULL,worker=NULL,
     completed_at=clock_timestamp(),error_code=reason
     WHERE (organization_id,campaign_id)=(o,c) AND state IN ('leased','queued') RETURNING id
 LOOP
   PERFORM procurement.emit(o,c,u,'task.cancelled','Görev durduruldu.',reason,j);
 END LOOP;
END $$;

CREATE FUNCTION procurement.command(c text,expected bigint,req uuid,body jsonb) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor record; r industrial.rfq_campaigns; p jsonb; target text; note text;
  action text:=body->>'action'; fp text; receipt industrial.command_receipts;
  key text:='campaign:'||req; j uuid; start_at timestamptz; finish_at timestamptz;
BEGIN
 SELECT * INTO actor FROM industrial.request_identity();
 IF session_user<>'pusula_app' OR actor.access_role IS DISTINCT FROM 'planner'
    OR NOT procurement.planner_valid(actor.organization_id,actor.user_id) THEN
   RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='planner_required';
 END IF;
 SELECT * INTO r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(actor.organization_id,c) FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='P0002',MESSAGE='campaign_missing'; END IF;
 fp:=encode(sha256(convert_to(jsonb_build_array(c,expected,actor.user_id,body)::text,'UTF8')),'hex');
 SELECT * INTO receipt FROM industrial.command_receipts WHERE (organization_id,id)=(r.organization_id,key);
 IF FOUND AND receipt.fingerprint=fp THEN RETURN receipt.revision; END IF;
 IF FOUND OR req IS NULL OR r.version IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='stale_version'; END IF;
 CASE action
 WHEN 'submit' THEN
   IF r.status='draft' THEN target:='awaiting_approval'; note:='Kampanya onaya sunuldu.'; END IF;
 WHEN 'approve' THEN
   IF r.status IN ('awaiting_approval','reapproval_required') THEN
     p:=procurement.parameters(r.organization_id,c);
     IF body->>'snapshot' IS DISTINCT FROM encode(sha256(convert_to(p::text,'UTF8')),'hex') THEN
       RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='stale_parameters';
     END IF;
     start_at:=clock_timestamp();
     finish_at:=coalesce((body->>'expiresAt')::timestamptz,start_at+interval '1 hour');
     IF finish_at IS NULL OR finish_at<=start_at OR finish_at>start_at+interval '24 hours'
        OR (body->>'maxTasks')::int IS DISTINCT FROM 1 THEN
       RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='invalid_policy';
     END IF;
     r.revision:=r.revision+1;
     INSERT INTO procurement.authorizations(organization_id,campaign_id,revision,approved_by,
       parameters,tools,channels,shared_fields,max_tasks,max_messages,valid_from,expires_at)
     VALUES(r.organization_id,c,r.revision,actor.user_id,p,ARRAY['synthetic.review'],ARRAY['internal'],
       ARRAY['material','quantity','deadline'],1,0,start_at,finish_at);
     target:='approved'; note:='Sentetik inceleme kapsamı onaylandı.';
   END IF;
 WHEN 'start','resume' THEN
   IF (action='start' AND r.status='approved') OR (action='resume' AND r.status='paused') THEN
     IF NOT EXISTS(SELECT FROM procurement.authorizations a WHERE (a.organization_id,a.campaign_id,a.revision)=(r.organization_id,c,r.revision)
       AND a.revoked_at IS NULL AND clock_timestamp() BETWEEN a.valid_from AND a.expires_at
       AND procurement.planner_valid(a.organization_id,a.approved_by)) THEN
       RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='authorization_invalid';
     END IF;
     target:='running'; note:='Sentetik görev yürütmeye açıldı.';
   END IF;
 WHEN 'pause' THEN
   IF r.status='running' THEN target:='paused'; note:='Kampanya duraklatıldı.'; END IF;
 WHEN 'revoke' THEN
   IF r.status IN ('approved','running','paused','failed','ready_for_evaluation') THEN
      target:='reapproval_required'; note:='Kampanya yetkisi geri çekildi.'; END IF;
 WHEN 'cancel' THEN
   IF r.status NOT IN ('cancelled','completed') THEN target:='cancelled'; note:='Kampanya iptal edildi.'; END IF;
 WHEN 'complete' THEN
   IF r.status='ready_for_evaluation' THEN target:='completed'; note:='Kampanya kapatıldı.'; END IF;
 WHEN 'amend' THEN
   IF r.status NOT IN ('completed','cancelled') AND (body ? 'quantity' OR body ? 'deadline' OR body ? 'certificate') THEN
     UPDATE industrial.purchase_requests SET quantity=coalesce((body->>'quantity')::numeric,quantity),
       deadline=coalesce((body->>'deadline')::date,deadline),
       required_certificate=coalesce(body->>'certificate',required_certificate)
       WHERE (organization_id,id)=(r.organization_id,r.request_id);
     -- The ERP invalidation trigger also covers direct changes to this request.
     SELECT * INTO STRICT r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(actor.organization_id,c);
     IF r.version<>expected AND r.status='reapproval_required' THEN
       INSERT INTO industrial.command_receipts VALUES(r.organization_id,key,fp,r.version,clock_timestamp());
       RETURN r.version;
     END IF;
     target:='reapproval_required'; note:='Kampanya koşulları yeniden onaya sunuldu.';
   END IF;
 ELSE NULL;
 END CASE;
 IF target IS NULL THEN RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='invalid_transition'; END IF;
 UPDATE industrial.rfq_campaigns SET status=target,version=version+1,revision=r.revision
   WHERE (organization_id,id)=(r.organization_id,c) RETURNING version INTO r.version;
 IF target IN ('reapproval_required','cancelled','completed') THEN
   PERFORM procurement.stop_tasks(r.organization_id,c,actor.user_id,action);
 END IF;
 IF target='paused' THEN
   FOR j IN UPDATE procurement.tasks SET state='queued',lease=NULL,lease_until=NULL,worker=NULL
      WHERE (organization_id,campaign_id)=(r.organization_id,c) AND state='leased' RETURNING id LOOP
     PERFORM procurement.emit(r.organization_id,c,actor.user_id,'task.released','Görev kiralaması sonlandırıldı.',action,j);
   END LOOP;
 END IF;
 IF action='approve' THEN
   INSERT INTO procurement.tasks(organization_id,campaign_id,revision,kind,state,idempotency_key)
   VALUES(r.organization_id,c,r.revision,'synthetic.review','queued','review') RETURNING id INTO j;
   PERFORM procurement.emit(r.organization_id,c,actor.user_id,'task.queued','Sentetik görev sıraya alındı.',action,j);
 END IF;
 PERFORM procurement.emit(r.organization_id,c,actor.user_id,'campaign.'||target,note,action);
 INSERT INTO industrial.command_receipts VALUES(r.organization_id,key,fp,r.version,clock_timestamp());
 RETURN r.version;
END $$;
ALTER FUNCTION procurement.command(text,bigint,uuid,jsonb) OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.command(text,bigint,uuid,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.command(text,bigint,uuid,jsonb) TO pusula_app;
REVOKE ALL ON FUNCTION procurement.emit(uuid,text,uuid,text,text,text,uuid),procurement.stop_tasks(uuid,text,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.emit(uuid,text,uuid,text,text,text,uuid),procurement.stop_tasks(uuid,text,uuid,text) TO pusula_dispatch;

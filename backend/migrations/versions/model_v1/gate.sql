CREATE FUNCTION procurement.reserve_model(job uuid,token uuid,rev bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j procurement.tasks; p model_gate.permits; m industrial.messages; d procurement.delivered_media;
 bytes bytea; model text; cost numeric; keys text[]; lim model_gate.limits; n int:=0; usage record;
BEGIN
 j:=procurement.checked_task(job,token,rev);
 SELECT * INTO p FROM model_gate.permits WHERE task=job AND principal_oid=session_user::regrole::oid
  AND (organization_id,campaign_id,revision)=(j.organization_id,j.campaign_id,rev) AND expires_at>clock_timestamp() FOR SHARE;
 IF NOT FOUND OR j.kind IS DISTINCT FROM 'extract_quote' THEN RETURN NULL; END IF;
 SELECT * INTO m FROM industrial.messages WHERE (organization_id,conversation_id)=(j.organization_id,j.conversation_id)
 AND sender='supplier' ORDER BY created_at DESC,id DESC LIMIT 1;
 IF m.id IS DISTINCT FROM p.message_id THEN RETURN NULL; END IF;
 SELECT * INTO d FROM procurement.delivered_media WHERE (organization_id,campaign_id,message_id)=(j.organization_id,j.campaign_id,m.id);
 bytes:=CASE WHEN p.operation='text' AND d.mime IS NULL THEN convert_to(m.body,'UTF8')
  WHEN (p.operation,d.mime) IN (('image','image/png'),('voice','audio/wav')) THEN d.content END;
 IF bytes IS NULL OR length(bytes)>1048576 OR sha256(bytes)<>p.digest OR NOT EXISTS
  (SELECT FROM model_gate.sources WHERE hash=p.digest AND operation=p.operation) THEN RETURN NULL; END IF;
 IF EXISTS (SELECT FROM procurement.discovery_candidates dc JOIN procurement.authorizations a
 ON (a.organization_id,a.campaign_id,a.revision)=(j.organization_id,j.campaign_id,rev)
 WHERE (dc.organization_id,dc.campaign_id,dc.revision)=(j.organization_id,j.campaign_id,(a.parameters->>'discoveryRevision')::bigint)
 AND a.parameters->'recipients' ? dc.supplier_id AND dc.catalog_digest IS DISTINCT FROM procurement.catalog_digest(j.organization_id,dc.supplier_id)) THEN RETURN NULL; END IF;
 model:=CASE WHEN p.operation='voice' THEN 'meta/muse-voice-transcribe-1.0' ELSE 'meta/muse-glimmer-30b' END;
 cost:=CASE WHEN p.operation='voice' THEN 0.00015 ELSE 0.05 END;
 keys:=ARRAY['project','org/'||j.organization_id,'campaign/'||j.organization_id||'/'||j.campaign_id,'model/'||model];
 FOR lim IN SELECT * FROM model_gate.limits WHERE scope=ANY(keys) ORDER BY scope FOR UPDATE LOOP
   n:=n+1;
   SELECT count(*) AS calls,count(*) FILTER(WHERE status<>'settled') AS slots,coalesce(sum(coalesce(actual,reserved)),0) AS spent
     INTO usage FROM model_gate.calls WHERE lim.scope=ANY(scopes);
   IF usage.calls>=lim.calls OR usage.slots>=lim.slots OR usage.spent+cost>lim.usd THEN RETURN NULL; END IF;
   UPDATE model_gate.limits SET slots=lim.slots WHERE scope=lim.scope;
 END LOOP;
 IF n<>4 THEN RETURN NULL; END IF;
 INSERT INTO model_gate.calls(task,scopes,reserved,status,dispatch_lease) VALUES(job,keys,cost,'reserved',token) ON CONFLICT DO NOTHING;
 IF NOT FOUND THEN RETURN NULL; END IF;
 RETURN jsonb_build_object('model',model,'operation',p.operation,'message',m.id,'digest',encode(p.digest,'hex'),
  'content',translate(encode(bytes,'base64'),chr(10)||chr(13),''),'max_tokens',768);
END $$;
CREATE FUNCTION procurement.settle_model(job uuid,usd numeric,prompt integer,completion integer) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE p model_gate.permits;
BEGIN
 SELECT * INTO STRICT p FROM model_gate.permits WHERE task=job AND principal_oid=session_user::regrole::oid;
 IF usd IS NULL THEN UPDATE model_gate.calls SET status='unknown' WHERE task=job AND status='reserved'; RETURN; END IF;
 IF usd<0 OR usd::text IN ('NaN','Infinity') OR prompt IS NULL OR completion IS NULL OR least(prompt,completion)<0 THEN RAISE EXCEPTION 'invalid_usage'; END IF;
 UPDATE model_gate.calls SET status='settled',actual=usd,finished_at=clock_timestamp() WHERE task=job AND status IN ('reserved','unknown');
 IF FOUND THEN INSERT INTO industrial.ai_usage VALUES(p.organization_id,job::text,'OpenRouter',
  CASE WHEN p.operation='voice' THEN 'meta/muse-voice-transcribe-1.0' ELSE 'meta/muse-glimmer-30b' END,
  prompt,completion,usd,clock_timestamp()); END IF;
END $$;
REVOKE ALL ON FUNCTION procurement.reserve_model(uuid,uuid,bigint),procurement.settle_model(uuid,numeric,int,int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.reserve_model(uuid,uuid,bigint),procurement.settle_model(uuid,numeric,int,int) TO pusula_job_api;
-- A job earmarked for a provider must never silently complete through the simulator.
ALTER FUNCTION procurement.outreach_effect(uuid,uuid,bigint,text,jsonb) RENAME TO offline_outreach_effect;
REVOKE EXECUTE ON FUNCTION procurement.offline_outreach_effect(uuid,uuid,bigint,text,jsonb) FROM pusula_job_api;
CREATE FUNCTION procurement.outreach_effect(job uuid,token uuid,rev bigint,tool text,proposal jsonb) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN IF EXISTS(SELECT FROM model_gate.permits WHERE task=job) THEN RETURN 'denied'; END IF;
 RETURN procurement.offline_outreach_effect(job,token,rev,tool,proposal); END $$;
REVOKE ALL ON FUNCTION procurement.outreach_effect(uuid,uuid,bigint,text,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.outreach_effect(uuid,uuid,bigint,text,jsonb) TO pusula_job_api;

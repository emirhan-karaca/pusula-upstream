-- A result created before this revision needs fresh discovery before it can authorize a recipient.
ALTER TABLE procurement.discovery_candidates ADD COLUMN catalog_digest bytea;
CREATE FUNCTION procurement.catalog_digest(o uuid,s text) RETURNS bytea
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT sha256(convert_to(jsonb_build_array(directory_profile,channel)::text,'UTF8'))
 FROM industrial.suppliers WHERE (organization_id,id)=(o,s)
$$;
CREATE FUNCTION procurement.snapshot_catalog() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 NEW.catalog_digest:=procurement.catalog_digest(NEW.organization_id,NEW.supplier_id);
 RETURN NEW;
END $$;
CREATE TRIGGER capture_catalog BEFORE INSERT ON procurement.discovery_candidates FOR EACH ROW EXECUTE FUNCTION procurement.snapshot_catalog();
REVOKE ALL ON FUNCTION procurement.catalog_digest(uuid,text),procurement.snapshot_catalog() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.catalog_digest(uuid,text),procurement.snapshot_catalog() TO pusula_dispatch;
ALTER FUNCTION procurement.workflow_plan(uuid,text,jsonb,jsonb) RENAME TO discovery_plan;
CREATE FUNCTION procurement.workflow_plan(o uuid,c text,p jsonb,b jsonb) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE n integer; follow_count integer; budget integer; messages integer; slots integer; dr bigint;
 recipients text[]; fields text[]; prior procurement.authorizations;
BEGIN
 IF b->>'action' IS DISTINCT FROM 'approve_outreach' THEN RETURN procurement.discovery_plan(o,c,p,b); END IF;
 dr:=(b->>'discoveryRevision')::bigint;
 SELECT * INTO prior FROM procurement.authorizations WHERE (organization_id,campaign_id,revision)=(o,c,dr)
   AND policy_version=2 AND revoke_reason='discovery_finished';
 IF NOT FOUND OR prior.parameters IS DISTINCT FROM p OR dr<>(SELECT max(revision) FROM procurement.authorizations
    WHERE organization_id=o AND campaign_id=c AND policy_version=2) THEN RAISE EXCEPTION 'discovery_stale'; END IF;
 recipients:=ARRAY(SELECT jsonb_array_elements_text(b->'suppliers') ORDER BY 1);
 fields:=ARRAY(SELECT jsonb_array_elements_text(b->'fields') ORDER BY 1);
 n:=cardinality(recipients); follow_count:=(b->>'maxFollowups')::int; budget:=(b->>'maxTasks')::int;
 messages:=(b->>'maxMessages')::int; slots:=(b->>'concurrency')::int;
 IF n NOT BETWEEN 1 AND 30 OR (SELECT count(DISTINCT x) FROM unnest(recipients)x)<>n
   OR NOT fields@>ARRAY['material','quantity','deadline'] OR NOT fields<@ARRAY['material','quantity','deadline','specification','certificate','destination']
   OR coalesce(follow_count,-1) NOT BETWEEN 0 AND 3 OR coalesce(budget,0) NOT BETWEEN n AND 600
   OR coalesce(messages,0) NOT BETWEEN n AND n*(1+follow_count) OR coalesce(slots,0) NOT BETWEEN 1 AND 4
   OR (SELECT count(*) FROM procurement.discovery_candidates WHERE (organization_id,campaign_id,revision)=(o,c,dr)
       AND supplier_id=ANY(recipients) AND contact_eligible AND catalog_digest=procurement.catalog_digest(o,supplier_id))<>n THEN RAISE EXCEPTION 'invalid_outreach_scope'; END IF;
 -- Enroll explicitly selected recipients while the campaign is still awaiting this approval.
 INSERT INTO industrial.campaign_suppliers(organization_id,id,campaign_id,supplier_id)
 SELECT o,gen_random_uuid()::text,c,s FROM unnest(recipients) s
 WHERE NOT EXISTS(SELECT FROM industrial.campaign_suppliers cp WHERE (cp.organization_id,cp.campaign_id,cp.supplier_id)=(o,c,s));
 RETURN jsonb_build_object('version',3,'tools',ARRAY['send_rfq','read_supplier_response','request_missing_information','extract_quote',
  'flag_technical_mismatch','request_human_review','complete_conversation'],'channels',ARRAY['synthetic'],'fields',fields,
  'tasks',budget,'messages',messages,'parameters',p||jsonb_build_object('recipients',recipients,'maxFollowups',follow_count,
  'concurrency',slots,'discoveryRevision',dr));
END $$;
ALTER FUNCTION procurement.seed_jobs(uuid,text,bigint,jsonb) RENAME TO seed_discovery;
CREATE FUNCTION procurement.seed_jobs(o uuid,c text,rev bigint,plan jsonb) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE sid text; pid text; thread text;
BEGIN
 IF (plan->>'version')::int<>3 THEN PERFORM procurement.seed_discovery(o,c,rev,plan); RETURN; END IF;
 FOR sid IN SELECT jsonb_array_elements_text(plan->'parameters'->'recipients') LOOP
   SELECT id INTO STRICT pid FROM industrial.campaign_suppliers WHERE (organization_id,campaign_id,supplier_id)=(o,c,sid);
   thread:=gen_random_uuid()::text;
   INSERT INTO industrial.conversations(organization_id,id,participant_id,status,updated_at,revision)
    VALUES(o,thread,pid,'pending_contact',clock_timestamp(),rev);
   INSERT INTO procurement.tasks(organization_id,campaign_id,revision,kind,state,idempotency_key,conversation_id)
    VALUES(o,c,rev,'send_rfq','queued',thread||':first',thread);
 END LOOP;
END $$;
REVOKE ALL ON FUNCTION procurement.workflow_plan(uuid,text,jsonb,jsonb), procurement.seed_jobs(uuid,text,bigint,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.workflow_plan(uuid,text,jsonb,jsonb), procurement.seed_jobs(uuid,text,bigint,jsonb) TO pusula_dispatch;

ALTER FUNCTION procurement.claim() RENAME TO claim_available;
REVOKE EXECUTE ON FUNCTION procurement.claim_available() FROM pusula_job_api;
CREATE FUNCTION procurement.claim() RETURNS TABLE(task_id uuid,lease_id uuid,revision bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE s record;r industrial.rfq_campaigns;slots int;
BEGIN
 SELECT * INTO s FROM procurement.lock_assignment(); IF NOT FOUND THEN RETURN; END IF;
 SELECT * INTO r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(s.org,s.campaign) FOR UPDATE;
 SELECT (parameters->>'concurrency')::int INTO slots FROM procurement.authorizations
 WHERE (organization_id,campaign_id,authorizations.revision)=(s.org,s.campaign,r.revision) AND policy_version=3;
 IF slots IS NOT NULL AND (SELECT count(*) FROM procurement.tasks t WHERE (t.organization_id,t.campaign_id,t.revision)=(s.org,s.campaign,r.revision)
    AND state='leased' AND lease_until>clock_timestamp())>=slots THEN RETURN; END IF;
 RETURN QUERY SELECT * FROM procurement.claim_available();
END $$;
ALTER FUNCTION procurement.claim() OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.claim() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.claim() TO pusula_job_api;

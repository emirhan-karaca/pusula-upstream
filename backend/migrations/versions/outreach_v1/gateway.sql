CREATE FUNCTION procurement.job_input(job uuid,token uuid,rev bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j procurement.tasks; evidence jsonb; media jsonb;
BEGIN
 j:=procurement.checked_task(job,token,rev); IF j.id IS NULL THEN RETURN NULL; END IF;
 IF j.kind='extract_quote' THEN
   SELECT raw INTO evidence FROM industrial.messages WHERE (organization_id,conversation_id)=(j.organization_id,j.conversation_id)
    AND sender='supplier' ORDER BY created_at DESC,id DESC LIMIT 1;
   SELECT jsonb_build_object('mime',mime,'data',translate(encode(content,'base64'),chr(10)||chr(13),''),'transcript',transcript)
   INTO media FROM procurement.delivered_media WHERE (organization_id,campaign_id,message_id)=(j.organization_id,j.campaign_id,evidence->>'message');
 END IF;
 RETURN jsonb_build_object('task',j.id,'lease',token,'revision',rev,'tool',j.kind,'evidence',evidence,'media',media);
END $$;
CREATE FUNCTION procurement.outreach_effect(job uuid,token uuid,rev bigint,tool text,proposal jsonb) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j procurement.tasks;a procurement.authorizations;
BEGIN
 j:=procurement.checked_task(job,token,rev);
 IF j.id IS NULL OR tool IS DISTINCT FROM j.kind THEN RETURN 'denied'; END IF;
 SELECT * INTO STRICT a FROM procurement.authorizations WHERE (organization_id,campaign_id,revision)=(j.organization_id,j.campaign_id,rev);
 IF a.policy_version<>3 OR NOT tool=ANY(a.tools) OR (tool<>'extract_quote' AND proposal IS NOT NULL) THEN RETURN 'denied'; END IF;
 IF EXISTS (SELECT FROM procurement.discovery_candidates d
    WHERE (d.organization_id,d.campaign_id,d.revision)=(j.organization_id,j.campaign_id,(a.parameters->>'discoveryRevision')::bigint)
    AND a.parameters->'recipients' ? d.supplier_id AND d.catalog_digest IS DISTINCT FROM procurement.catalog_digest(j.organization_id,d.supplier_id)) THEN
   UPDATE industrial.rfq_campaigns SET status='reapproval_required',version=version+1 WHERE (organization_id,id)=(j.organization_id,j.campaign_id);
   PERFORM procurement.stop_tasks(j.organization_id,j.campaign_id,a.approved_by,'directory_changed');
   PERFORM procurement.emit(j.organization_id,j.campaign_id,a.approved_by,'campaign.reapproval_required','Onaylı adayın dizin kaydı değişti. Yeni keşif ve onay gerekiyor.','catalog');
   RETURN 'denied';
 END IF;
 PERFORM procurement.outreach_step(j,a,proposal);
 RETURN 'recorded';
END $$;
CREATE FUNCTION procurement.close_threads() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF NEW.status IN ('cancelled','reapproval_required','failed') AND NEW.status IS DISTINCT FROM OLD.status THEN
   UPDATE industrial.conversations v SET status=CASE WHEN NEW.status='failed' THEN 'failed' ELSE 'cancelled' END,
   updated_at=clock_timestamp() FROM industrial.campaign_suppliers p
   WHERE (v.organization_id,v.participant_id)=(p.organization_id,p.id)
    AND (p.organization_id,p.campaign_id,v.revision)=(NEW.organization_id,NEW.id,OLD.revision)
    AND v.status NOT IN ('quote_ready','not_eligible','no_response','human_review_required','cancelled','failed');
 END IF; RETURN NULL;
END $$;
ALTER FUNCTION procurement.job_input(uuid,uuid,bigint) OWNER TO pusula_dispatch;
ALTER FUNCTION procurement.outreach_effect(uuid,uuid,bigint,text,jsonb) OWNER TO pusula_dispatch;
ALTER FUNCTION procurement.close_threads() OWNER TO pusula_dispatch;
CREATE TRIGGER close_outreach_threads AFTER UPDATE OF status ON industrial.rfq_campaigns FOR EACH ROW EXECUTE FUNCTION procurement.close_threads();
REVOKE ALL ON FUNCTION procurement.job_input(uuid,uuid,bigint), procurement.outreach_effect(uuid,uuid,bigint,text,jsonb),
 procurement.close_threads(),procurement.quote_amount(text),procurement.outreach_step(procurement.tasks,procurement.authorizations,jsonb),
 procurement.interpret(procurement.tasks,procurement.authorizations,industrial.conversations,jsonb),
 procurement.receive_reply(procurement.tasks,procurement.authorizations,industrial.conversations,text),
 procurement.send_template(procurement.tasks,procurement.authorizations,industrial.conversations,text),
 procurement.handoff(procurement.tasks,text,text),procurement.enqueue(procurement.tasks,procurement.authorizations,text,int,interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.quote_amount(text),procurement.outreach_step(procurement.tasks,procurement.authorizations,jsonb),
 procurement.interpret(procurement.tasks,procurement.authorizations,industrial.conversations,jsonb),
 procurement.receive_reply(procurement.tasks,procurement.authorizations,industrial.conversations,text),
 procurement.send_template(procurement.tasks,procurement.authorizations,industrial.conversations,text),
 procurement.handoff(procurement.tasks,text,text),procurement.enqueue(procurement.tasks,procurement.authorizations,text,int,interval) TO pusula_dispatch;
GRANT EXECUTE ON FUNCTION procurement.job_input(uuid,uuid,bigint),procurement.outreach_effect(uuid,uuid,bigint,text,jsonb) TO pusula_job_api;

CREATE OR REPLACE FUNCTION procurement.resolve_review(c text,thread text,v bigint,k uuid,choice text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE i record; r industrial.rfq_campaigns; h procurement.handoffs; fp text; receipt industrial.command_receipts;
BEGIN
 SELECT * INTO i FROM industrial.request_identity();
 IF session_user<>'pusula_app' OR i.access_role IS DISTINCT FROM 'planner' OR NOT procurement.planner_valid(i.organization_id,i.user_id)
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='planner_required'; END IF;
 SELECT * INTO r FROM industrial.rfq_campaigns WHERE (organization_id,id)=(i.organization_id,c) FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='P0002',MESSAGE='missing'; END IF;
 fp:=encode(sha256(convert_to(jsonb_build_array(c,thread,v,choice,i.user_id)::text,'UTF8')),'hex');
 SELECT * INTO receipt FROM industrial.command_receipts WHERE (organization_id,id)=(i.organization_id,'review:'||k);
 IF FOUND AND receipt.fingerprint=fp THEN RETURN; END IF;
 IF FOUND OR k IS NULL OR r.version IS DISTINCT FROM v OR choice IS NULL OR choice NOT IN ('closed','new_approval','taken_over') THEN RAISE EXCEPTION 'stale_review'; END IF;
 SELECT * INTO h FROM procurement.handoffs WHERE (organization_id,campaign_id,conversation_id)=(i.organization_id,c,thread) FOR UPDATE;
 IF NOT FOUND OR h.resolution IS NOT NULL THEN RAISE EXCEPTION 'review_unavailable'; END IF;
 IF choice='taken_over' AND (
   r.status NOT IN ('running','paused','ready_for_evaluation','completed') OR NOT EXISTS(
     SELECT FROM industrial.conversations WHERE (organization_id,id,revision)=(i.organization_id,thread,r.revision)
   )
 ) THEN RAISE EXCEPTION 'stale_review'; END IF;
 IF choice='new_approval' THEN
   IF NOT EXISTS(SELECT FROM industrial.conversations WHERE (organization_id,id,revision)=(i.organization_id,thread,r.revision))
   THEN RAISE EXCEPTION 'stale_review'; END IF;
   PERFORM procurement.command(c,v,k,jsonb_build_object('action','revoke'));
 ELSE
   UPDATE industrial.rfq_campaigns SET version=version+1 WHERE (organization_id,id)=(i.organization_id,c);
 END IF;
 UPDATE procurement.handoffs SET resolution=choice,resolved_by=i.user_id,resolved_at=clock_timestamp()
  WHERE (organization_id,conversation_id)=(i.organization_id,thread);
 PERFORM procurement.emit(i.organization_id,c,i.user_id,
   CASE choice WHEN 'taken_over' THEN 'review.taken_over' ELSE 'review.resolved' END,
   CASE choice WHEN 'taken_over' THEN 'Görüşme planlamacıya devredildi.' ELSE 'İnsan inceleme kararı kaydedildi.' END,
   'planner');
 INSERT INTO industrial.command_receipts VALUES(i.organization_id,'review:'||k,fp,v+1,clock_timestamp());
END $$;

CREATE TABLE industrial.offer_reviews (
 organization_id uuid NOT NULL,id uuid NOT NULL,campaign_id varchar(100) NOT NULL,revision bigint NOT NULL,
 conversation_id varchar(100) NOT NULL,source_message varchar(100) NOT NULL,offer_version int NOT NULL CHECK(offer_version>=0),
 reviewed_values jsonb NOT NULL CHECK(jsonb_typeof(reviewed_values)='object'),
 reason text NOT NULL CHECK(length(reason) BETWEEN 8 AND 500),reviewed_by uuid NOT NULL,
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(organization_id,id),
 FOREIGN KEY(organization_id,campaign_id) REFERENCES industrial.rfq_campaigns,
 FOREIGN KEY(organization_id,conversation_id) REFERENCES industrial.conversations,
 FOREIGN KEY(organization_id,source_message) REFERENCES industrial.messages,
 FOREIGN KEY(organization_id,reviewed_by) REFERENCES industrial.memberships
);
CREATE INDEX offer_reviews_offer ON industrial.offer_reviews(organization_id,campaign_id,revision,conversation_id,reviewed_at DESC);
ALTER TABLE industrial.purchase_drafts
 DROP CONSTRAINT purchase_drafts_check,
 ADD COLUMN campaign_id varchar(100),ADD COLUMN approved_by uuid,
 ADD COLUMN decision_snapshot jsonb, ADD COLUMN discount_amount numeric(16,2) NOT NULL DEFAULT 0,
 ADD FOREIGN KEY(organization_id,campaign_id) REFERENCES industrial.rfq_campaigns,
 ADD FOREIGN KEY(organization_id,approved_by) REFERENCES industrial.memberships,
 ADD CONSTRAINT purchase_drafts_amounts_check CHECK(quantity>0 AND unit_price>=0 AND freight>=0 AND tax>=0
   AND discount_amount BETWEEN 0 AND round(quantity*unit_price,2)
   AND total=round(quantity*unit_price,2)-discount_amount+freight+tax),
 ADD CONSTRAINT purchase_drafts_decision_scope CHECK(campaign_id IS NULL OR
  (status='draft' AND approved_by IS NOT NULL AND decision_snapshot IS NOT NULL));
CREATE UNIQUE INDEX purchase_drafts_campaign ON industrial.purchase_drafts(organization_id,campaign_id) WHERE campaign_id IS NOT NULL;

CREATE FUNCTION procurement.decision_lock(c text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE actor record; campaign industrial.rfq_campaigns;
BEGIN
 SELECT * INTO actor FROM industrial.request_identity();
 IF session_user<>'pusula_app' OR actor.access_role IS DISTINCT FROM 'planner'
   OR NOT procurement.planner_valid(actor.organization_id,actor.user_id)
 THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='planner_required'; END IF;
 SELECT * INTO campaign FROM industrial.rfq_campaigns
 WHERE (organization_id,id)=(actor.organization_id,c) FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='P0002',MESSAGE='campaign_missing'; END IF;
 IF campaign.status<>'ready_for_evaluation' AND NOT (
   campaign.status='completed' AND EXISTS(
    SELECT FROM industrial.purchase_drafts WHERE (organization_id,campaign_id)=(actor.organization_id,c)
   )
 ) THEN RAISE EXCEPTION 'campaign_not_ready'; END IF;
 RETURN campaign.revision;
END $$;

CREATE FUNCTION procurement.record_offer_review(c text,thread text,message text,v int,k uuid,edits jsonb,note text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a record; orig industrial.offer_reviews; rev bigint;
BEGIN
 rev:=procurement.decision_lock(c);
 SELECT * INTO a FROM industrial.request_identity();
 SELECT * INTO orig FROM industrial.offer_reviews WHERE (organization_id,id)=(a.organization_id,k);
 IF FOUND THEN
  IF (orig.campaign_id,orig.conversation_id,orig.source_message,orig.offer_version,
      orig.reviewed_values,orig.reason,orig.reviewed_by)
     IS NOT DISTINCT FROM (c,thread,message,v,edits,note,a.user_id) THEN RETURN; END IF;
  RAISE EXCEPTION 'review_conflict';
 END IF;
 IF EXISTS(SELECT FROM industrial.purchase_drafts WHERE (organization_id,campaign_id)=(a.organization_id,c))
 OR NOT EXISTS(
   SELECT FROM industrial.conversations t JOIN industrial.campaign_suppliers s
    ON (s.organization_id,s.id)=(t.organization_id,t.participant_id)
   JOIN industrial.messages m ON (m.organization_id,m.conversation_id)=(t.organization_id,t.id)
   WHERE (t.organization_id,s.campaign_id,t.revision,t.id,m.id)=(a.organization_id,c,rev,thread,message) AND m.sender='supplier'
   AND (v=0 AND m.model_analysis->>'status'='review' OR EXISTS(
    SELECT FROM procurement.quote_versions q WHERE (q.organization_id,q.conversation_id,q.version,q.message_id)
      =(a.organization_id,thread,v,message)))
 ) THEN RAISE EXCEPTION 'review_source_changed'; END IF;
 INSERT INTO industrial.offer_reviews(organization_id,id,campaign_id,revision,conversation_id,source_message,offer_version,reviewed_values,reason,reviewed_by)
 VALUES(a.organization_id,k,c,rev,thread,message,v,edits,note,a.user_id);
 UPDATE industrial.rfq_campaigns SET version=version+1 WHERE (organization_id,id)=(a.organization_id,c);
 PERFORM procurement.emit(a.organization_id,c,a.user_id,'decision.offer_reviewed','Teklif alanları kaynaklarıyla birlikte incelendi.','planner');
END $$;

CREATE FUNCTION procurement.make_decision_draft(c text,thread text,message text,v int,k uuid,snapshot jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a record; req industrial.purchase_requests; rev bigint; participant text; offer jsonb:=snapshot->'selected';
 vals jsonb:=snapshot->'terms'; amounts jsonb:=offer->'amounts'; price numeric; freight numeric; discount numeric;
 net numeric; vat numeric; tax numeric; total numeric; quotation text:='decision:'||k; existing industrial.purchase_drafts;
BEGIN
 rev:=procurement.decision_lock(c);
 SELECT * INTO a FROM industrial.request_identity();
 SELECT * INTO existing FROM industrial.purchase_drafts WHERE (organization_id,campaign_id)=(a.organization_id,c);
 IF FOUND THEN
   IF (existing.id,existing.approved_by)=(k::text,a.user_id) THEN RETURN; END IF;
   RAISE EXCEPTION 'draft_already_exists';
 END IF;
 SELECT p.* INTO STRICT req FROM industrial.rfq_campaigns t JOIN industrial.purchase_requests p
 ON (t.organization_id,t.request_id)=(p.organization_id,p.id) WHERE (t.organization_id,t.id)=(a.organization_id,c);
 SELECT s.id INTO participant FROM industrial.conversations t JOIN industrial.campaign_suppliers s
 ON (s.organization_id,s.id)=(t.organization_id,t.participant_id)
 JOIN industrial.messages m ON (m.organization_id,m.conversation_id)=(t.organization_id,t.id)
 WHERE (t.organization_id,s.campaign_id,t.revision,t.id,m.id)=(a.organization_id,c,rev,thread,message)
 AND m.sender='supplier' AND (v=0 AND EXISTS(SELECT FROM industrial.offer_reviews rr
    WHERE (rr.organization_id,rr.id,rr.source_message)=(a.organization_id,(offer->>'review_id')::uuid,message))
   OR EXISTS(SELECT FROM procurement.quote_versions q
    WHERE (q.organization_id,q.conversation_id,q.version,q.message_id)=(a.organization_id,thread,v,message)));
 IF NOT FOUND OR (snapshot->>'revision')::bigint IS DISTINCT FROM rev
 OR offer->>'status' IS DISTINCT FROM 'eligible' OR vals->>'technical' IS DISTINCT FROM 'conforming'
 OR vals->>'currency' IS DISTINCT FROM 'TRY'
 OR ((vals->>'delivery')::date BETWEEN (clock_timestamp() AT TIME ZONE 'Europe/Istanbul')::date AND req.deadline) IS NOT TRUE
 OR ((vals->>'validUntil')::date >= (clock_timestamp() AT TIME ZONE 'Europe/Istanbul')::date) IS NOT TRUE
 OR ((vals->>'stock')::numeric >= req.quantity AND (vals->>'offered')::numeric >= req.quantity) IS NOT TRUE
 OR (amounts->>'quantity')::numeric IS DISTINCT FROM req.quantity
 THEN RAISE EXCEPTION 'offer_not_eligible'; END IF;
 price:=(vals->>'unitPrice')::numeric;
 freight:=(vals->>'freight')::numeric;
 discount:=(vals->>'discountPct')::numeric;
 vat:=(vals->>'vatPct')::numeric;
 IF price IS NULL OR freight IS NULL OR discount IS NULL OR vat IS NULL OR price<0 OR freight<0
 OR discount NOT BETWEEN 0 AND 100 OR vat NOT BETWEEN 0 AND 100 THEN RAISE EXCEPTION 'invalid_amounts'; END IF;
 net:=round(req.quantity*price*(1-discount/100),2);
 tax:=round((net+freight)*vat/100,2);
 total:=net+freight+tax;
 IF (amounts->>'total')::numeric IS DISTINCT FROM total
 OR (amounts->>'tax')::numeric IS DISTINCT FROM tax THEN RAISE EXCEPTION 'amounts_changed'; END IF;
 INSERT INTO industrial.quotations(organization_id,id,participant_id,reference,available,unit_price,freight,currency,delivery_date,terms,created_at)
 VALUES(a.organization_id,quotation,participant,quotation,(vals->>'stock')::numeric,price,freight,'TRY',
      (vals->>'delivery')::date,jsonb_build_object('sourceMessage',message,'version',v,'review',offer->'review_id'),clock_timestamp());
 INSERT INTO industrial.purchase_drafts(organization_id,id,quote_id,quantity,unit_price,freight,tax,total,status,created_at,
    campaign_id,approved_by,decision_snapshot,discount_amount)
 VALUES(a.organization_id,k::text,quotation,req.quantity,price,freight,tax,total,'draft',clock_timestamp(),
    c,a.user_id,snapshot,round(req.quantity*price,2)-net);
 UPDATE industrial.rfq_campaigns SET status='completed',version=version+1 WHERE (organization_id,id)=(a.organization_id,c);
 PERFORM procurement.emit(a.organization_id,c,a.user_id,'purchase.draft_created','Satın alma taslağı kullanıcı onayıyla kaydedildi.','planner');
END $$;
REVOKE ALL ON FUNCTION procurement.decision_lock(text),procurement.record_offer_review(text,text,text,int,uuid,jsonb,text),
  procurement.make_decision_draft(text,text,text,int,uuid,jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.decision_lock(text),procurement.record_offer_review(text,text,text,int,uuid,jsonb,text),
  procurement.make_decision_draft(text,text,text,int,uuid,jsonb) TO pusula_app;
ALTER FUNCTION procurement.decision_lock(text) OWNER TO pusula_dispatch;
ALTER FUNCTION procurement.record_offer_review(text,text,text,int,uuid,jsonb,text) OWNER TO pusula_dispatch;
ALTER FUNCTION procurement.make_decision_draft(text,text,text,int,uuid,jsonb) OWNER TO pusula_dispatch;
CREATE POLICY decision_app ON industrial.offer_reviews TO pusula_dispatch
 USING(session_user='pusula_app' AND procurement.in_scope(organization_id))
 WITH CHECK(session_user='pusula_app' AND procurement.in_scope(organization_id));
CREATE POLICY decision_app ON industrial.purchase_drafts TO pusula_dispatch
 USING(session_user='pusula_app' AND procurement.in_scope(organization_id) AND campaign_id IS NOT NULL)
 WITH CHECK(session_user='pusula_app' AND procurement.in_scope(organization_id) AND campaign_id IS NOT NULL);
GRANT SELECT,INSERT ON industrial.offer_reviews,industrial.purchase_drafts TO pusula_dispatch;

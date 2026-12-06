CREATE FUNCTION procurement.quote_amount(v text) RETURNS numeric LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
 SELECT CASE WHEN v ~ '^[0-9]{1,10}([.][0-9]{1,6})?$' THEN v::numeric END
$$;

CREATE FUNCTION procurement.interpret(j procurement.tasks,a procurement.authorizations,t industrial.conversations,proposal jsonb) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE m industrial.messages; previous jsonb; evidence jsonb:='{}'; k text; val text; state text; origin text;
 why text; missing text; next_tool text; ver int; values_map jsonb:='{}'; signal text; qty numeric:=(a.parameters->>'quantity')::numeric;
 subtotal numeric; total numeric; freight numeric; discount numeric; tax numeric; unit_price numeric;
 keys text[]:=ARRAY['code','technical','stock','offered','unitPrice','currency','discountPct','vatPct','freight','minimum','pack',
   'delivery','partial','paymentDays','depositPct','warranty','returns','validUntil'];
BEGIN
 SELECT * INTO STRICT m FROM industrial.messages WHERE (organization_id,conversation_id)=(j.organization_id,t.id) AND sender='supplier'
 ORDER BY created_at DESC,id DESC LIMIT 1;
 IF t.status<>'response_received' OR proposal IS DISTINCT FROM jsonb_build_object('message',m.id,'signal',m.raw->'signal','facts',m.raw->'facts')
 THEN RAISE EXCEPTION 'ungrounded_observation'; END IF;
 signal:=proposal->>'signal';
 SELECT fields,version+1 INTO previous,ver FROM procurement.quote_versions WHERE (organization_id,conversation_id)=(j.organization_id,t.id)
 ORDER BY version DESC LIMIT 1;
 ver:=coalesce(ver,1);
 IF signal IN ('nda','commitment','unsafe','restricted_terms','request_competitor') THEN why:=signal;
 ELSE
  FOREACH k IN ARRAY keys LOOP
    IF NOT (proposal->'facts' ? k) THEN
      evidence:=evidence||jsonb_build_object(k,coalesce(previous->k,jsonb_build_object('status','unknown','value',NULL,'sourceId',NULL,'sourceType',NULL)));
    ELSE
      val:=proposal->'facts'->>k;state:='reported';
      IF k=ANY(ARRAY['stock','offered','unitPrice','discountPct','vatPct','freight','minimum','pack','paymentDays','depositPct']) AND
         (procurement.quote_amount(val) IS NULL OR (k IN ('discountPct','vatPct','depositPct') AND procurement.quote_amount(val)>100)
          OR (k IN ('unitPrice','freight') AND procurement.quote_amount(val)<>round(procurement.quote_amount(val),2))
          OR (k='pack' AND procurement.quote_amount(val)=0)) THEN state:='conflicting'; END IF;
      IF k IN ('delivery','validUntil') AND (val !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' OR NOT pg_input_is_valid(val,'date')) THEN state:='conflicting'; END IF;
      IF previous->k->>'status'='reported' AND previous->k->>'value'<>val AND signal<>'revision' THEN state:='conflicting'; END IF;
      origin:=CASE WHEN (m.raw->'attachmentFields') ? k THEN m.raw->>'medium' ELSE 'message' END;
      evidence:=evidence||jsonb_build_object(k,jsonb_build_object('status',state,'value',val,'sourceId',m.id,'sourceType',origin));
    END IF;
    values_map:=values_map||jsonb_build_object(k,evidence->k->'value');
    IF evidence->k->>'status'='conflicting' THEN why:='financial_conflict'; END IF;
    IF evidence->k->>'status'='unknown' AND missing IS NULL THEN missing:=k; END IF;
  END LOOP;
  unit_price:=procurement.quote_amount(values_map->>'unitPrice');discount:=procurement.quote_amount(values_map->>'discountPct');
  freight:=procurement.quote_amount(values_map->>'freight'); tax:=procurement.quote_amount(values_map->>'vatPct');
  subtotal:=round(qty*unit_price*(1-discount/100),2);
  IF proposal->'facts' ? 'declaredNet' AND procurement.quote_amount(proposal->'facts'->>'declaredNet') IS DISTINCT FROM subtotal THEN
    why:='financial_conflict';
    evidence:=jsonb_set(evidence,'{unitPrice,status}','"conflicting"');
    evidence:=evidence||jsonb_build_object('declaredNet',jsonb_build_object('value',proposal->'facts'->'declaredNet','status','conflicting','sourceId',m.id,'sourceType','message'));
  END IF;
  IF why IS NULL THEN
   CASE
   WHEN values_map->>'currency'<>'TRY' THEN why:='currency_review';
   WHEN signal='alternative' OR values_map->>'code'<>a.parameters->'technical'->>'code' THEN why:='technical_mismatch';
   WHEN values_map->>'technical'<>'conforming' THEN why:='technical_uncertainty';
   WHEN procurement.quote_amount(values_map->>'stock')=0 THEN why:='not_available';
   WHEN procurement.quote_amount(values_map->>'offered')<qty OR procurement.quote_amount(values_map->>'stock')<qty THEN
     why:=CASE WHEN values_map->>'partial'='two lots' THEN 'partial_delivery' ELSE 'insufficient_stock' END;
   WHEN procurement.quote_amount(values_map->>'minimum')>qty OR mod(qty,nullif(procurement.quote_amount(values_map->>'pack'),0))<>0 THEN why:='lot_size';
   WHEN (values_map->>'delivery')::date>(a.parameters->>'deadline')::date THEN why:='late_delivery';
   ELSE NULL;
   END CASE;
  END IF;
  IF why IS NULL AND missing IS NULL THEN total:=subtotal+freight+round((subtotal+freight)*tax/100,2); END IF;
  INSERT INTO procurement.quote_versions(organization_id,campaign_id,conversation_id,version,message_id,fields,total_try,requested_quantity)
   VALUES(j.organization_id,j.campaign_id,t.id,ver,m.id,evidence,total,qty);
  IF total IS NOT NULL THEN
   INSERT INTO industrial.quotations(organization_id,id,participant_id,reference,available,unit_price,freight,currency,delivery_date,terms,created_at)
   VALUES(j.organization_id,gen_random_uuid()::text,t.participant_id,t.id||':'||ver,(values_map->>'stock')::numeric,unit_price,freight,'TRY',
     (values_map->>'delivery')::date,jsonb_build_object('version',ver,'quantity',qty,'subtotal',subtotal,'total',total,'sourceMessage',m.id),clock_timestamp());
  END IF;
 END IF;
 IF signal='revision_pending' THEN missing:='revision'; END IF;
 IF why='technical_mismatch' THEN next_tool:='flag_technical_mismatch';
 ELSIF why IN ('not_available','insufficient_stock') THEN next_tool:='complete_conversation';
 ELSIF why IS NOT NULL THEN next_tool:='request_human_review';
 ELSIF missing IS NOT NULL AND t.round<= (a.parameters->>'maxFollowups')::int THEN next_tool:='request_missing_information';
 ELSIF missing IS NOT NULL THEN why:='critical_info_missing'; next_tool:='request_human_review';
 ELSE next_tool:='complete_conversation'; END IF;
 UPDATE industrial.conversations SET next_field=missing,reason=why,
   status=CASE WHEN next_tool='request_missing_information' THEN 'follow_up_required' ELSE 'response_received' END,
   updated_at=clock_timestamp() WHERE (organization_id,id)=(j.organization_id,t.id);
 IF NOT procurement.enqueue(j,a,next_tool,t.round) THEN PERFORM procurement.handoff(j,'task_budget',m.id); END IF;
END $$;

CREATE FUNCTION procurement.outreach_step(j procurement.tasks,a procurement.authorizations,proposal jsonb) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE t industrial.conversations; s text; msg text;
BEGIN
 SELECT v.* INTO STRICT t FROM industrial.conversations v JOIN industrial.campaign_suppliers p ON (p.organization_id,p.id)=(v.organization_id,v.participant_id)
 WHERE (v.organization_id,v.id,v.revision,p.campaign_id)=(j.organization_id,j.conversation_id,j.revision,j.campaign_id) FOR UPDATE OF v;
 SELECT supplier_id INTO STRICT s FROM industrial.campaign_suppliers WHERE (organization_id,id)=(j.organization_id,t.participant_id);
 IF NOT (a.parameters->'recipients' ? s) OR a.channels<>ARRAY['synthetic'] THEN RAISE EXCEPTION 'supplier_outside_scope'; END IF;
 CASE j.kind
 WHEN 'send_rfq','request_missing_information' THEN PERFORM procurement.send_template(j,a,t,s);
 WHEN 'read_supplier_response' THEN PERFORM procurement.receive_reply(j,a,t,s);
 WHEN 'extract_quote' THEN PERFORM procurement.interpret(j,a,t,proposal);
 WHEN 'flag_technical_mismatch','request_human_review' THEN
   SELECT id INTO msg FROM industrial.messages WHERE (organization_id,conversation_id)=(j.organization_id,t.id) AND sender='supplier' ORDER BY created_at DESC LIMIT 1;
   PERFORM procurement.handoff(j,t.reason,msg);
 WHEN 'complete_conversation' THEN
   UPDATE industrial.conversations SET status=CASE WHEN t.reason IS NULL THEN 'quote_ready' ELSE 'not_eligible' END,
     updated_at=clock_timestamp() WHERE (organization_id,id)=(j.organization_id,t.id);
 ELSE RAISE EXCEPTION 'unsupported_tool';
 END CASE;
 PERFORM procurement.finish_job(j,a.approved_by);
 SELECT * INTO STRICT t FROM industrial.conversations WHERE (organization_id,id)=(j.organization_id,t.id);
 PERFORM procurement.emit(j.organization_id,j.campaign_id,a.approved_by,'conversation.'||t.status,
   'Sentetik görüşme · '||s||' · '|| CASE t.status WHEN 'quote_ready' THEN 'Teklif hazır.' WHEN 'human_review_required' THEN 'İnsan incelemesi gerekiyor.'
    WHEN 'no_response' THEN 'Yanıt süresi doldu.' WHEN 'follow_up_required' THEN 'Ek bilgi gerekiyor.'
    WHEN 'awaiting_response' THEN 'Mesaj kaydedildi.' WHEN 'not_eligible' THEN 'Teklif kapsam dışı.' ELSE 'Yanıt işleniyor.' END,j.kind,j.id);
 IF NOT EXISTS(SELECT FROM industrial.conversations v JOIN industrial.campaign_suppliers p ON (p.organization_id,p.id)=(v.organization_id,v.participant_id)
  WHERE (v.organization_id,p.campaign_id,v.revision)=(j.organization_id,j.campaign_id,j.revision)
   AND v.status NOT IN ('quote_ready','not_eligible','human_review_required','no_response','cancelled','failed')) THEN
   UPDATE industrial.rfq_campaigns SET status='ready_for_evaluation',version=version+1 WHERE (organization_id,id)=(j.organization_id,j.campaign_id);
   PERFORM procurement.emit(j.organization_id,j.campaign_id,a.approved_by,'campaign.ready_for_evaluation','Görüşmeler sonuçlandı veya insan incelemesine devredildi.',j.kind,j.id);
 END IF;
END $$;

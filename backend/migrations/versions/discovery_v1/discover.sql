CREATE FUNCTION procurement.discover(j procurement.tasks,a procurement.authorizations) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 INSERT INTO procurement.discovery_candidates(organization_id,campaign_id,revision,supplier_id,technical_status,evidence,contact_eligible)
 SELECT j.organization_id,j.campaign_id,j.revision,s.id,decision.status,
  jsonb_build_object('name',s.name,'category',d->>'category','kind',d->>'kind','brand',d->'fields'->>'brand',
    'source',d->>'source','asOf',d->>'asOf','city',s.city,'region',d->>'region','channel',s.channel,
    'matched',f.matched,'missing',f.missing,'conflicts',f.conflicts,'certificate',cert.ok,
    'localOrders',coalesce(h.orders,0),'existingParticipant',cs.id IS NOT NULL,
    'reason',CASE decision.status WHEN 'compatible' THEN 'Teknik katalog alanları ve belge eşleşti.'
      WHEN 'verify' THEN 'Teknik bilgi veya belge teyidi gerekli.' ELSE 'Teknik katalogda çelişki var.' END),
   decision.status<>'incompatible' AND (d->>'syntheticChannel')::boolean AND coalesce(d->>'region'=a.parameters->>'region',false)
 FROM industrial.suppliers s CROSS JOIN LATERAL (SELECT s.directory_profile AS d) directory
 LEFT JOIN industrial.campaign_suppliers cs ON (cs.organization_id,cs.campaign_id,cs.supplier_id)=(j.organization_id,j.campaign_id,s.id)
 LEFT JOIN LATERAL (SELECT p.orders FROM industrial.supplier_performance p
    WHERE (p.organization_id,p.supplier_id)=(j.organization_id,s.id) ORDER BY p.period_end DESC,p.id LIMIT 1) h ON true
 CROSS JOIN LATERAL (SELECT
   ARRAY(SELECT key FROM jsonb_each_text(a.parameters->'technical') WHERE d->'fields'->>key=value ORDER BY key) AS matched,
   ARRAY(SELECT key FROM jsonb_each_text(a.parameters->'technical') WHERE d->'fields'->>key IS NULL ORDER BY key) AS missing,
   ARRAY(SELECT key FROM jsonb_each_text(a.parameters->'technical') WHERE d->'fields'->>key<>value ORDER BY key) AS conflicts) f
 CROSS JOIN LATERAL (SELECT coalesce((d->'certificates') ? (a.parameters->>'certificate'),false) ok) cert
 CROSS JOIN LATERAL (SELECT CASE WHEN cardinality(f.conflicts)>0 THEN 'incompatible'
   WHEN cardinality(f.missing)>0 OR NOT cert.ok OR NOT (a.parameters->'technical' ? 'code') THEN 'verify' ELSE 'compatible' END status) decision
 WHERE s.organization_id=j.organization_id AND d->>'category'=a.parameters->>'category';
 PERFORM procurement.finish_job(j,a.approved_by);
 UPDATE industrial.rfq_campaigns SET status='reapproval_required',version=version+1 WHERE (organization_id,id)=(j.organization_id,j.campaign_id);
 PERFORM procurement.stop_tasks(j.organization_id,j.campaign_id,a.approved_by,'discovery_finished');
 PERFORM procurement.emit(j.organization_id,j.campaign_id,a.approved_by,'discovery.finished','Keşif tamamlandı. İletişim için ayrı onay gerekiyor.',j.kind,j.id);
END $$;
CREATE FUNCTION procurement.execute_job(job uuid,token uuid,rev bigint) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE j procurement.tasks; a procurement.authorizations;
BEGIN
 j:=procurement.checked_task(job,token,rev);
 IF j.id IS NULL THEN RETURN 'denied'; END IF;
 IF j.kind='synthetic.review' THEN RETURN procurement.perform_tool(job,token,rev,j.kind,'internal',ARRAY['material','quantity','deadline']); END IF;
 SELECT * INTO STRICT a FROM procurement.authorizations WHERE (organization_id,campaign_id,revision)=(j.organization_id,j.campaign_id,rev);
 IF a.policy_version<>2 OR j.kind<>'discover_suppliers' THEN RETURN 'denied'; END IF;
 PERFORM procurement.discover(j,a);
 RETURN 'recorded';
END $$;
ALTER FUNCTION procurement.execute_job(uuid,uuid,bigint) OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.execute_job(uuid,uuid,bigint),procurement.discover(procurement.tasks,procurement.authorizations) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.discover(procurement.tasks,procurement.authorizations) TO pusula_dispatch;
GRANT EXECUTE ON FUNCTION procurement.execute_job(uuid,uuid,bigint) TO pusula_job_api;

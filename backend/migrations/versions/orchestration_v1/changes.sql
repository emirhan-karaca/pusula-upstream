-- Database triggers cover ERP import, later connectors and operator corrections.
CREATE FUNCTION procurement.need_change() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE x jsonb:=to_jsonb(NEW); y jsonb:=to_jsonb(OLD); item jsonb:=coalesce(x,y);
 o uuid:=(item->>'organization_id')::uuid; k text:=item->>TG_ARGV[0]; r record; baseline numeric; current_daily numeric;
BEGIN
 IF TG_OP='UPDATE' AND (x-ARRAY['synced_at','source','computed_at'])=(y-ARRAY['synced_at','source','computed_at']) THEN RETURN NULL; END IF;
 IF TG_TABLE_NAME='stock_movements' AND (x->>'kind') IS DISTINCT FROM 'receipt' AND (y->>'kind') IS DISTINCT FROM 'receipt' THEN RETURN NULL; END IF;
 IF TG_TABLE_NAME='inventory' AND TG_OP='UPDATE' AND (x->'on_hand',x->'reserved') IS NOT DISTINCT FROM
    (y->'on_hand',y->'reserved') THEN RETURN NULL; END IF;
 IF TG_TABLE_NAME='materials' AND TG_OP='UPDATE' AND
   (x->'specification',x->'lead_days',x->'lead_unit',x->'unit') IS NOT DISTINCT FROM
   (y->'specification',y->'lead_days',y->'lead_unit',y->'unit') THEN RETURN NULL; END IF;
 FOR r IN SELECT c.id,c.revision,c.status FROM industrial.rfq_campaigns c
    JOIN industrial.purchase_requests p ON (p.organization_id,p.id)=(c.organization_id,c.request_id)
    WHERE c.organization_id=o AND CASE TG_TABLE_NAME
      WHEN 'purchase_requests' THEN p.id=k WHEN 'campaign_suppliers' THEN c.id=k OR c.id=y->>'campaign_id'
      ELSE p.material_id=k OR p.material_id=y->>TG_ARGV[0] END
    ORDER BY c.id FOR UPDATE OF c
 LOOP
   IF r.status NOT IN ('approved','running','paused','ready_for_evaluation') THEN CONTINUE; END IF;
   DECLARE a procurement.authorizations;
   BEGIN
     SELECT * INTO a FROM procurement.authorizations WHERE (organization_id,campaign_id,revision)=(o,r.id,r.revision) AND revoked_at IS NULL;
     IF NOT FOUND THEN CONTINUE; END IF;
     IF TG_TABLE_NAME='stock_forecasts' THEN
       baseline:=(a.parameters->>'daily')::numeric; current_daily:=(x->'result'->>'daily')::numeric;
       IF (x->'result'->>'confidence') IS NOT DISTINCT FROM (a.parameters->>'confidence')
         AND (current_daily IS NOT DISTINCT FROM baseline OR abs(current_daily-baseline)<abs(baseline)*0.10) THEN CONTINUE; END IF;
     END IF;
     UPDATE industrial.rfq_campaigns SET status='reapproval_required',version=version+1 WHERE (organization_id,id)=(o,r.id);
     PERFORM procurement.stop_tasks(o,r.id,a.approved_by,'scope_changed');
     PERFORM procurement.emit(o,r.id,a.approved_by,'campaign.reapproval_required','Malzeme ihtiyacı veya kampanya kapsamı değişti.',TG_TABLE_NAME);
   END;
 END LOOP;
 RETURN NULL;
END $$;
ALTER FUNCTION procurement.need_change() OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.need_change() FROM PUBLIC;

-- Reinstating the same membership must not resurrect an old approval.
CREATE FUNCTION procurement.revoke_planner() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE entry record; u uuid; o uuid;
BEGIN
 IF TG_TABLE_NAME='memberships' THEN
   IF NEW.active AND NEW.role='planner' THEN RETURN NULL; END IF;
   u:=NEW.user_id; o:=NEW.organization_id;
 ELSE
   IF NEW.active THEN RETURN NULL; END IF;
   u:=NEW.id;
 END IF;
 FOR entry IN SELECT c.organization_id,c.id FROM industrial.rfq_campaigns c
   JOIN procurement.authorizations a ON (a.organization_id,a.campaign_id,a.revision)=(c.organization_id,c.id,c.revision)
   WHERE a.approved_by=u AND a.revoked_at IS NULL AND (o IS NULL OR c.organization_id=o)
   ORDER BY c.organization_id,c.id FOR UPDATE OF c
 LOOP
   UPDATE industrial.rfq_campaigns SET status='reapproval_required',version=version+1 WHERE (organization_id,id)=(entry.organization_id,entry.id);
   PERFORM procurement.stop_tasks(entry.organization_id,entry.id,u,'approver_revoked');
   PERFORM procurement.emit(entry.organization_id,entry.id,u,'campaign.reapproval_required','Onaylayan kişinin yetkisi geri çekildi.','membership');
 END LOOP;
 RETURN NULL;
END $$;
ALTER FUNCTION procurement.revoke_planner() OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.revoke_planner() FROM PUBLIC;
CREATE TRIGGER procurement_membership_change AFTER UPDATE OF role,active ON industrial.memberships
FOR EACH ROW EXECUTE FUNCTION procurement.revoke_planner();
CREATE TRIGGER procurement_user_change AFTER UPDATE OF active ON industrial.users
FOR EACH ROW EXECUTE FUNCTION procurement.revoke_planner();

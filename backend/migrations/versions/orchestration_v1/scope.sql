-- This small owner routine resolves authenticated PostgreSQL logins, never a client GUC.
CREATE FUNCTION procurement.assignment() RETURNS TABLE(org uuid,campaign text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT organization_id,campaign_id::text FROM procurement.worker_assignments
 WHERE principal=session_user AND principal_oid=session_user::regrole::oid AND active
   AND database_oid=(SELECT oid FROM pg_database WHERE datname=current_database())
$$;
REVOKE ALL ON FUNCTION procurement.assignment() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.assignment() TO pusula_dispatch;
GRANT EXECUTE ON FUNCTION industrial.request_identity() TO pusula_dispatch;

CREATE FUNCTION procurement.in_scope(o uuid,c text DEFAULT NULL) RETURNS boolean
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT CASE WHEN session_user='pusula_app' THEN EXISTS
   (SELECT FROM industrial.request_identity() i WHERE i.organization_id=o)
   WHEN session_user='pusula_owner' THEN true
   ELSE EXISTS(SELECT FROM procurement.assignment() a WHERE a.org=o AND (c IS NULL OR c=a.campaign)) END
$$;
REVOKE ALL ON FUNCTION procurement.in_scope(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.in_scope(uuid,text) TO pusula_dispatch;

-- A membership downgrade/revocation and an effective action serialize on these rows.
CREATE FUNCTION procurement.planner_valid(o uuid,u uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 PERFORM 1 FROM industrial.memberships m JOIN industrial.users a ON a.id=m.user_id
 WHERE m.organization_id=o AND m.user_id=u AND m.active AND m.role='planner' AND a.active FOR SHARE OF m,a;
 RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION procurement.planner_valid(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.planner_valid(uuid,uuid) TO pusula_dispatch;

DO $$
DECLARE t text; condition text;
BEGIN
 FOREACH t IN ARRAY ARRAY['authorizations','tasks','events'] LOOP
   EXECUTE format('ALTER TABLE procurement.%I ENABLE ROW LEVEL SECURITY',t);
   EXECUTE format('ALTER TABLE procurement.%I FORCE ROW LEVEL SECURITY',t);
   EXECUTE format('CREATE POLICY dispatch_scope ON procurement.%I TO pusula_dispatch USING (procurement.in_scope(organization_id,campaign_id)) WITH CHECK(procurement.in_scope(organization_id,campaign_id))',t);
   EXECUTE format('CREATE POLICY web_read ON procurement.%I FOR SELECT TO pusula_app USING (organization_id=(SELECT organization_id FROM industrial.request_identity()))',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['rfq_campaigns','purchase_requests','materials','stock_forecasts','campaign_suppliers','command_receipts','audit_logs'] LOOP
   condition:=CASE t WHEN 'rfq_campaigns' THEN 'procurement.in_scope(organization_id,id)'
     WHEN 'campaign_suppliers' THEN 'procurement.in_scope(organization_id,campaign_id)'
     ELSE 'procurement.in_scope(organization_id)' END;
   EXECUTE format('CREATE POLICY orchestration_scope ON industrial.%I TO pusula_dispatch USING (%s) WITH CHECK (%s)',t,condition,condition);
 END LOOP;
END $$;
GRANT SELECT ON procurement.events,procurement.authorizations TO pusula_app;
GRANT SELECT(id,organization_id,campaign_id,revision,kind,state,priority,attempts,max_attempts,
    run_after,created_at,completed_at,error_code) ON procurement.tasks TO pusula_app;
GRANT SELECT,INSERT ON procurement.events,procurement.authorizations,procurement.tasks TO pusula_dispatch;
GRANT UPDATE(revoked_at,revoke_reason) ON procurement.authorizations TO pusula_dispatch;
GRANT UPDATE(state,attempts,run_after,worker,lease,lease_until,completed_at,error_code) ON procurement.tasks TO pusula_dispatch;
GRANT USAGE ON SEQUENCE procurement.events_id_seq TO pusula_dispatch;
GRANT SELECT ON industrial.rfq_campaigns,industrial.purchase_requests,industrial.materials,
 industrial.stock_forecasts,industrial.campaign_suppliers,industrial.command_receipts TO pusula_dispatch;
GRANT UPDATE(status,revision,version) ON industrial.rfq_campaigns TO pusula_dispatch;
GRANT UPDATE(quantity,deadline,required_certificate) ON industrial.purchase_requests TO pusula_dispatch;
GRANT INSERT ON industrial.command_receipts,industrial.audit_logs TO pusula_dispatch;

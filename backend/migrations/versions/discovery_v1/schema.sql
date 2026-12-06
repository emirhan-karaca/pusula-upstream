ALTER TABLE industrial.materials ADD COLUMN discovery_requirements jsonb;
ALTER TABLE industrial.suppliers ADD COLUMN directory_profile jsonb;
ALTER TABLE procurement.authorizations DROP CONSTRAINT authorizations_policy_version_check,
 DROP CONSTRAINT authorizations_tools_check,
 ADD CONSTRAINT workflow_policy CHECK((policy_version=1 AND tools=ARRAY['synthetic.review'])
   OR (policy_version=2 AND tools=ARRAY['discover_suppliers']));
ALTER TABLE procurement.tasks DROP CONSTRAINT tasks_kind_check,
 ADD CONSTRAINT tasks_kind_check CHECK(kind IN ('synthetic.review','discover_suppliers'));
CREATE TABLE procurement.discovery_candidates(
 organization_id uuid NOT NULL, campaign_id varchar(100) NOT NULL, revision bigint NOT NULL,
 supplier_id varchar(100) NOT NULL, technical_status text NOT NULL CHECK(technical_status IN ('compatible','incompatible','verify')),
 evidence jsonb NOT NULL, contact_eligible boolean NOT NULL,
 PRIMARY KEY(organization_id,campaign_id,revision,supplier_id),
 FOREIGN KEY(organization_id,campaign_id,revision) REFERENCES procurement.authorizations,
 FOREIGN KEY(organization_id,supplier_id) REFERENCES industrial.suppliers
);
ALTER TABLE procurement.discovery_candidates ENABLE ROW LEVEL SECURITY;
ALTER TABLE procurement.discovery_candidates FORCE ROW LEVEL SECURITY;
CREATE POLICY discovery_scope ON procurement.discovery_candidates TO pusula_dispatch
 USING(procurement.in_scope(organization_id,campaign_id)) WITH CHECK(procurement.in_scope(organization_id,campaign_id));
CREATE POLICY discovery_read ON procurement.discovery_candidates FOR SELECT TO pusula_app
 USING(organization_id=(SELECT organization_id FROM industrial.request_identity()));
GRANT SELECT,INSERT ON procurement.discovery_candidates TO pusula_dispatch;
GRANT SELECT ON procurement.discovery_candidates TO pusula_app;
CREATE POLICY discovery_catalog ON industrial.suppliers FOR SELECT TO pusula_dispatch USING(procurement.in_scope(organization_id));
CREATE POLICY discovery_history ON industrial.supplier_performance FOR SELECT TO pusula_dispatch USING(procurement.in_scope(organization_id));
GRANT SELECT ON industrial.suppliers,industrial.supplier_performance TO pusula_dispatch;

ALTER FUNCTION procurement.parameters(uuid,text) RENAME TO base_parameters;
CREATE FUNCTION procurement.parameters(o uuid,c text) RETURNS jsonb LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT p||jsonb_build_object('technical',coalesce(m.discovery_requirements,'{}'::jsonb)||jsonb_build_object('specification',m.specification),
     'category',m.category,'region',CASE WHEN p->>'destination' IN ('Bursa NOSAB fabrika','OSTİM deposu') THEN 'TR' END)
 FROM procurement.base_parameters(o,c) p JOIN industrial.materials m ON (m.organization_id,m.id)=(o,p->>'material')
$$;
REVOKE ALL ON FUNCTION procurement.parameters(uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.parameters(uuid,text) TO pusula_app,pusula_dispatch;

-- Preserve the original ABI but never allow the single-task completion path to operate on later policies.
ALTER FUNCTION procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) RENAME TO review_effect;
REVOKE EXECUTE ON FUNCTION procurement.review_effect(uuid,uuid,bigint,text,text,text[]) FROM pusula_job_api;
CREATE FUNCTION procurement.perform_tool(job uuid,token uuid,rev bigint,tool text,channel text,fields text[])
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF tool IS DISTINCT FROM 'synthetic.review' THEN RETURN 'denied'; END IF;
 RETURN procurement.review_effect(job,token,rev,tool,channel,fields);
END $$;
ALTER FUNCTION procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) OWNER TO pusula_dispatch;
REVOKE ALL ON FUNCTION procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) TO pusula_job_api;

DROP FUNCTION procurement.execute_job(uuid,uuid,bigint),procurement.discover(procurement.tasks,procurement.authorizations),
 procurement.finish_job(procurement.tasks,uuid),procurement.checked_task(uuid,uuid,bigint),
 procurement.approve_workflow(text,bigint,uuid,jsonb),procurement.workflow_plan(uuid,text,jsonb,jsonb),procurement.seed_jobs(uuid,text,bigint,jsonb);
DROP FUNCTION procurement.perform_tool(uuid,uuid,bigint,text,text,text[]);
ALTER FUNCTION procurement.review_effect(uuid,uuid,bigint,text,text,text[]) RENAME TO perform_tool;
GRANT EXECUTE ON FUNCTION procurement.perform_tool(uuid,uuid,bigint,text,text,text[]) TO pusula_job_api;
DROP FUNCTION procurement.parameters(uuid,text);
ALTER FUNCTION procurement.base_parameters(uuid,text) RENAME TO parameters;
DROP TABLE procurement.discovery_candidates;
DROP POLICY discovery_catalog ON industrial.suppliers;
DROP POLICY discovery_history ON industrial.supplier_performance;
REVOKE SELECT ON industrial.suppliers,industrial.supplier_performance FROM pusula_dispatch;
ALTER TABLE industrial.suppliers DROP COLUMN directory_profile;
ALTER TABLE industrial.materials DROP COLUMN discovery_requirements;
ALTER TABLE procurement.authorizations DROP CONSTRAINT workflow_policy,ADD CHECK(policy_version=1),ADD CHECK(tools=ARRAY['synthetic.review']);
ALTER TABLE procurement.tasks DROP CONSTRAINT tasks_kind_check,ADD CHECK(kind='synthetic.review');

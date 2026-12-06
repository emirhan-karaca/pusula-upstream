DROP FUNCTION procurement.reserve_model(uuid,uuid,bigint),procurement.settle_model(uuid,numeric,int,int),procurement.outreach_effect(uuid,uuid,bigint,text,jsonb);
ALTER FUNCTION procurement.offline_outreach_effect(uuid,uuid,bigint,text,jsonb) RENAME TO outreach_effect;
GRANT EXECUTE ON FUNCTION procurement.outreach_effect(uuid,uuid,bigint,text,jsonb) TO pusula_job_api;
DROP TRIGGER synthetic_image ON supplier_sim.mailboxes;
DROP FUNCTION model_gate.register_image();
DROP TABLE model_gate.calls,model_gate.permits,model_gate.sources,model_gate.limits;
DROP SCHEMA model_gate;
ALTER TABLE industrial.messages DROP COLUMN model_analysis;

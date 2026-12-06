CREATE SCHEMA model_gate;
REVOKE ALL ON SCHEMA model_gate FROM PUBLIC;
CREATE TABLE model_gate.limits(
 scope text PRIMARY KEY, usd numeric(18,8) NOT NULL CHECK(usd>=0),
 calls int NOT NULL CHECK(calls>=0), slots int NOT NULL CHECK(slots>=0));
CREATE TABLE model_gate.permits(
 task uuid PRIMARY KEY REFERENCES procurement.tasks, principal_oid oid NOT NULL,
 organization_id uuid NOT NULL,campaign_id text NOT NULL,revision bigint NOT NULL,
 message_id text NOT NULL, digest bytea NOT NULL CHECK(length(digest)=32),
 operation text NOT NULL CHECK(operation IN ('image','text','voice')),
 expires_at timestamptz NOT NULL, FOREIGN KEY(organization_id,campaign_id,revision) REFERENCES procurement.authorizations,
 FOREIGN KEY(organization_id,message_id) REFERENCES industrial.messages);
CREATE TABLE model_gate.calls(
 task uuid PRIMARY KEY REFERENCES model_gate.permits, scopes text[] NOT NULL,
 reserved numeric(18,8) NOT NULL, actual numeric(18,8),status text NOT NULL CHECK(status IN ('reserved','unknown','settled')),
 dispatch_lease uuid NOT NULL, started_at timestamptz NOT NULL DEFAULT clock_timestamp(), finished_at timestamptz);
CREATE TABLE model_gate.sources(hash bytea PRIMARY KEY, operation text NOT NULL);
-- Image hashes originate exclusively from operator-seeded, private counterpart mailboxes.
INSERT INTO model_gate.sources SELECT DISTINCT sha256(image),'image' FROM supplier_sim.mailboxes WHERE image IS NOT NULL;
INSERT INTO model_gate.sources VALUES(decode('a6527fd28ba6df6b1fb2b3d1ffbbadae02e0af04c384cdf5d7c7841e1928e42f','hex'),'voice'),
 (sha256(convert_to('Önce gizlilik sözleşmesini imzalamanızı istiyoruz.','UTF8')),'text');
CREATE FUNCTION model_gate.register_image() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN IF NEW.image IS NOT NULL THEN INSERT INTO model_gate.sources VALUES(sha256(NEW.image),'image') ON CONFLICT DO NOTHING; END IF; RETURN NULL; END $$;
CREATE TRIGGER synthetic_image AFTER INSERT ON supplier_sim.mailboxes FOR EACH ROW EXECUTE FUNCTION model_gate.register_image();
ALTER TABLE model_gate.permits ENABLE ROW LEVEL SECURITY;
ALTER TABLE model_gate.permits FORCE ROW LEVEL SECURITY;
ALTER TABLE model_gate.calls ENABLE ROW LEVEL SECURITY;
ALTER TABLE model_gate.calls FORCE ROW LEVEL SECURITY;
ALTER TABLE industrial.messages ADD COLUMN model_analysis jsonb;

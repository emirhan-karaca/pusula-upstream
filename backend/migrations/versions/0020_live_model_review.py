"""Source-bound live model results and a shared daily reservation ledger."""

from alembic import op

from migrations.tenant_policies import protect, require_empty

revision = "0020_live_model_review"
down_revision = "0019_verified_purchase_savings"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE model_gate.live_daily (
            day date PRIMARY KEY,
            reserved numeric(12, 6) NOT NULL CHECK (reserved>=0),
            halted boolean NOT NULL DEFAULT false
        );
        CREATE TABLE industrial.live_model_calls (
            organization_id uuid NOT NULL,
            id uuid NOT NULL,
            actor_id uuid NOT NULL,
            thread_id varchar(100),
            source_key varchar(110) NOT NULL,
            digest char(64) NOT NULL,
            model varchar(60) NOT NULL,
            day date NOT NULL,
            reserve_usd numeric(12,6) NOT NULL,
            actual_usd numeric(17,10),
            state text NOT NULL CHECK (state IN ('pending','ready','failed')),
            result jsonb,
            failure text,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(organization_id,id),
            UNIQUE(organization_id,source_key,digest,model),
            FOREIGN KEY(organization_id,actor_id) REFERENCES industrial.memberships(organization_id,user_id),
            FOREIGN KEY(organization_id,thread_id) REFERENCES industrial.live_mail_threads(organization_id,id)
        );
        CREATE INDEX live_model_calls_thread ON industrial.live_model_calls(organization_id,thread_id,created_at);

        CREATE FUNCTION industrial.reserve_live_model(amount numeric, ceiling numeric) RETURNS date
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, industrial AS $$
        DECLARE usage_day date := (now() AT TIME ZONE 'UTC')::date;
                reserved_day date;
        BEGIN
            IF (SELECT access_role FROM industrial.request_identity()) IS DISTINCT FROM 'planner'
               OR amount IS NULL OR ceiling IS NULL OR NOT (amount > 0 AND amount <= ceiling AND ceiling <= 100) THEN
                RETURN NULL;
            END IF;
            INSERT INTO model_gate.live_daily(day,reserved) VALUES (usage_day,amount)
            ON CONFLICT(day) DO UPDATE SET reserved=live_daily.reserved+excluded.reserved
              WHERE NOT live_daily.halted AND live_daily.reserved+excluded.reserved<=ceiling
            RETURNING day INTO reserved_day;
            RETURN reserved_day;
        END $$;

        CREATE FUNCTION industrial.halt_live_model_day(usage_day date) RETURNS void
        LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, industrial AS $$
            UPDATE model_gate.live_daily SET halted=true WHERE day=usage_day
                AND (SELECT access_role FROM industrial.request_identity()) = 'planner'
        $$;
        REVOKE ALL ON FUNCTION industrial.reserve_live_model(numeric,numeric) FROM PUBLIC;
        REVOKE ALL ON FUNCTION industrial.halt_live_model_day(date) FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION industrial.reserve_live_model(numeric,numeric) TO pusula_app;
        GRANT EXECUTE ON FUNCTION industrial.halt_live_model_day(date) TO pusula_app;
    """)
    protect("live_model_calls", write=True, update="state,result,failure,actual_usd")


def downgrade():
    require_empty(("live_model_calls",))
    op.execute("""
        DROP FUNCTION industrial.halt_live_model_day(date);
        DROP FUNCTION industrial.reserve_live_model(numeric,numeric);
        DROP TABLE industrial.live_model_calls;
        DROP TABLE model_gate.live_daily;
    """)

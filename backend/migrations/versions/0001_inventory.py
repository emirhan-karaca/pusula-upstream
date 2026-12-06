"""Industrial inventory, ERP, demo sessions and tenant policies."""

from alembic import op

from migrations.auth_sql import AUTH_SQL, SIGNATURES
from migrations.tenant_policies import protect, require_empty

revision = '0001_inventory'
down_revision = None
branch_labels = None
depends_on = None

TABLES = ('organizations', 'users', 'memberships', 'sessions', 'rate_limits', 'erp_connections', 'suppliers', 'supplier_performance', 'materials', 'inventory', 'stock_movements', 'open_purchase_orders', 'expected_arrivals', 'production_requirements', 'stock_forecasts', 'recommendations', 'documents', 'purchase_records', 'audit_logs', 'command_receipts')
DDL = (
    """CREATE TABLE industrial.organizations (
    id UUID NOT NULL,
    slug VARCHAR(50) NOT NULL,
    name VARCHAR(150) NOT NULL,
    location VARCHAR(120) NOT NULL,
    as_of DATE NOT NULL,
    revision BIGINT NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (slug)
)""",
    """CREATE TABLE industrial.users (
    id UUID NOT NULL,
    username VARCHAR(80) NOT NULL,
    name VARCHAR(100) NOT NULL,
    password_hash TEXT NOT NULL,
    active BOOLEAN NOT NULL,
    demo BOOLEAN NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (username)
)""",
    """CREATE TABLE industrial.memberships (
    organization_id UUID NOT NULL,
    user_id UUID NOT NULL,
    role VARCHAR(10) NOT NULL,
    active BOOLEAN NOT NULL,
    PRIMARY KEY (organization_id, user_id),
    CHECK (role IN ('planner', 'viewer')),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id),
    FOREIGN KEY(user_id) REFERENCES industrial.users (id)
)""",
    """CREATE TABLE industrial.sessions (
    digest VARCHAR(64) NOT NULL,
    organization_id UUID NOT NULL,
    user_id UUID NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (digest),
    FOREIGN KEY(organization_id, user_id) REFERENCES industrial.memberships (organization_id, user_id)
)""",
    """CREATE TABLE industrial.rate_limits (
    bucket VARCHAR(64) NOT NULL,
    hits INTEGER NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (bucket)
)""",
    """CREATE TABLE industrial.erp_connections (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    status VARCHAR(15) NOT NULL,
    last_sync TIMESTAMP WITH TIME ZONE,
    last_attempt TIMESTAMP WITH TIME ZONE,
    report JSONB NOT NULL,
    PRIMARY KEY (organization_id, id),
    CHECK (id IN ('synthetic', 'excel_csv')),
    CHECK (status IN ('connected', 'disconnected', 'error')),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.suppliers (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    name VARCHAR(150) NOT NULL,
    city VARCHAR(80) NOT NULL,
    category VARCHAR(80) NOT NULL,
    channel VARCHAR(40) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.supplier_performance (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    supplier_id VARCHAR(100) NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    orders INTEGER NOT NULL,
    on_time_percent NUMERIC(5, 2),
    defect_percent NUMERIC(5, 2),
    spend NUMERIC(16, 2) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, supplier_id) REFERENCES industrial.suppliers (organization_id, id),
    UNIQUE (organization_id, supplier_id, period_start, period_end),
    CHECK (period_end >= period_start AND orders >= 0 AND spend >= 0),
    CHECK (on_time_percent BETWEEN 0 AND 100 AND defect_percent BETWEEN 0 AND 100),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.materials (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    sku VARCHAR(80) NOT NULL,
    name VARCHAR(180) NOT NULL,
    category VARCHAR(80) NOT NULL,
    unit VARCHAR(12) NOT NULL,
    specification VARCHAR(240) NOT NULL,
    production_line VARCHAR(120) NOT NULL,
    supplier_id VARCHAR(100),
    lead_days INTEGER NOT NULL,
    lead_unit VARCHAR(10) NOT NULL,
    safety NUMERIC(20, 6) NOT NULL,
    target_days INTEGER NOT NULL,
    minimum_order NUMERIC(20, 6) NOT NULL,
    pack_size NUMERIC(20, 6) NOT NULL,
    previous_price NUMERIC(16, 2) NOT NULL,
    current_price NUMERIC(16, 2) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, supplier_id) REFERENCES industrial.suppliers (organization_id, id),
    UNIQUE (organization_id, sku),
    CHECK (unit IN ('adet', 'ton', 'm') AND lead_unit IN ('calendar', 'business')),
    CHECK (lead_days BETWEEN 1 AND 60 AND target_days BETWEEN 1 AND 90),
    CHECK (safety >= 0 AND minimum_order >= 0 AND pack_size > 0 AND previous_price >= 0 AND current_price >= 0),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.inventory (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    as_of DATE NOT NULL,
    on_hand NUMERIC(20, 6) NOT NULL,
    reserved NUMERIC(20, 6) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, id) REFERENCES industrial.materials (organization_id, id),
    CHECK (on_hand >= 0 AND reserved BETWEEN 0 AND on_hand),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.stock_movements (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    material_id VARCHAR(100) NOT NULL,
    date DATE NOT NULL,
    kind VARCHAR(12) NOT NULL,
    quantity NUMERIC(20, 6) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, material_id) REFERENCES industrial.materials (organization_id, id),
    CHECK ((kind = 'consumption' AND quantity < 0) OR (kind = 'receipt' AND quantity > 0) OR (kind = 'adjustment' AND quantity <> 0)),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.open_purchase_orders (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    material_id VARCHAR(100) NOT NULL,
    remaining NUMERIC(20, 6) NOT NULL,
    due_date DATE NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, material_id) REFERENCES industrial.materials (organization_id, id),
    CHECK (remaining > 0),
    UNIQUE (organization_id, material_id, id),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.expected_arrivals (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    material_id VARCHAR(100) NOT NULL,
    order_id VARCHAR(100),
    date DATE NOT NULL,
    quantity NUMERIC(20, 6) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, material_id) REFERENCES industrial.materials (organization_id, id),
    FOREIGN KEY(organization_id, material_id, order_id) REFERENCES industrial.open_purchase_orders (organization_id, material_id, id),
    CHECK (quantity > 0),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.production_requirements (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    material_id VARCHAR(100) NOT NULL,
    date DATE NOT NULL,
    quantity NUMERIC(20, 6) NOT NULL,
    reserved NUMERIC(20, 6) NOT NULL,
    kind VARCHAR(12) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, material_id) REFERENCES industrial.materials (organization_id, id),
    CHECK (quantity > 0 AND reserved BETWEEN 0 AND quantity AND kind IN ('covered', 'incremental')),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.stock_forecasts (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    as_of DATE NOT NULL,
    model_version VARCHAR(30) NOT NULL,
    result JSONB NOT NULL,
    computed_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, id) REFERENCES industrial.materials (organization_id, id),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.recommendations (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    material_id VARCHAR(100) NOT NULL,
    kind VARCHAR(32) NOT NULL,
    active BOOLEAN NOT NULL,
    evidence JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, material_id) REFERENCES industrial.stock_forecasts (organization_id, id),
    UNIQUE (organization_id, material_id, kind),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.documents (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    supplier_id VARCHAR(100),
    kind VARCHAR(80) NOT NULL,
    reference VARCHAR(100) NOT NULL,
    date DATE NOT NULL,
    status VARCHAR(12) NOT NULL,
    summary VARCHAR(240) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, supplier_id) REFERENCES industrial.suppliers (organization_id, id),
    UNIQUE (organization_id, source, reference),
    CHECK (status IN ('available', 'review', 'approved')),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.purchase_records (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    material_id VARCHAR(100) NOT NULL,
    supplier_id VARCHAR(100) NOT NULL,
    date DATE NOT NULL,
    quantity NUMERIC(20, 6) NOT NULL,
    unit_price NUMERIC(16, 2) NOT NULL,
    total NUMERIC(16, 2) NOT NULL,
    currency VARCHAR(3) NOT NULL,
    source VARCHAR(32) NOT NULL,
    synced_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, material_id) REFERENCES industrial.materials (organization_id, id),
    FOREIGN KEY(organization_id, supplier_id) REFERENCES industrial.suppliers (organization_id, id),
    CHECK (quantity > 0 AND unit_price >= 0 AND total = round(quantity * unit_price, 2) AND currency = 'TRY'),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.audit_logs (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    actor_id UUID NOT NULL,
    action VARCHAR(40) NOT NULL,
    outcome VARCHAR(12) NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    summary JSONB NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES industrial.memberships (organization_id, user_id),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.command_receipts (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    fingerprint VARCHAR(64) NOT NULL,
    revision BIGINT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
)


def upgrade():
    op.execute("CREATE SCHEMA industrial")
    op.execute("CREATE EXTENSION pgcrypto WITH SCHEMA industrial")
    op.execute("GRANT USAGE ON SCHEMA industrial TO pusula_app")
    for statement in DDL:
        op.execute(statement)
    op.execute("CREATE INDEX ix_movements_material_date ON industrial.stock_movements (organization_id, material_id, date)")
    op.execute("CREATE INDEX ix_audit_org_date ON industrial.audit_logs (organization_id, occurred_at DESC)")
    op.execute("CREATE INDEX ix_sessions_user_expiry ON industrial.sessions (user_id, expires_at)")
    op.execute("CREATE INDEX ix_rate_expires ON industrial.rate_limits (expires_at)")
    for statement in AUTH_SQL:
        op.execute(statement)
    for signature in SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION industrial.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION industrial.{signature} TO pusula_app")
    protect("organizations", key="id", write=True, update="revision, updated_at, as_of")
    for table in ('suppliers', 'supplier_performance', 'documents', 'purchase_records'):
        protect(table)
    protect("stock_movements", write=True, update=False)
    for table in ('erp_connections', 'materials', 'inventory', 'open_purchase_orders', 'expected_arrivals', 'production_requirements', 'stock_forecasts', 'recommendations'):
        protect(table, write=True)
    protect("audit_logs", write=True, update=False)
    protect("command_receipts", write=True, update=False)


def downgrade():
    require_empty(TABLES)
    for table in reversed(TABLES):
        op.drop_table(table, schema="industrial")
    for signature in reversed(SIGNATURES):
        op.execute(f"DROP FUNCTION industrial.{signature}")
    op.execute("DROP EXTENSION pgcrypto")
    op.execute("DROP SCHEMA industrial")

"""Procurement catalog and usage ledger."""

from alembic import op

from migrations.tenant_policies import protect, require_empty

revision = '0002_procurement'
down_revision = '0001_inventory'
branch_labels = None
depends_on = None

TABLES = ('purchase_requests', 'rfq_campaigns', 'campaign_suppliers', 'conversations', 'messages', 'quotations', 'purchase_drafts', 'ai_usage')
DDL = (
    """CREATE TABLE industrial.purchase_requests (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    material_id VARCHAR(100) NOT NULL,
    quantity NUMERIC(20, 6) NOT NULL,
    deadline DATE NOT NULL,
    destination VARCHAR(120) NOT NULL,
    required_certificate VARCHAR(80) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, material_id) REFERENCES industrial.materials (organization_id, id),
    CHECK (quantity > 0),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.rfq_campaigns (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    request_id VARCHAR(100) NOT NULL,
    status VARCHAR(20) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, request_id) REFERENCES industrial.purchase_requests (organization_id, id),
    UNIQUE (organization_id, request_id),
    CHECK (status IN ('awaiting_approval', 'running', 'completed')),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.campaign_suppliers (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    campaign_id VARCHAR(100) NOT NULL,
    supplier_id VARCHAR(100) NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, campaign_id) REFERENCES industrial.rfq_campaigns (organization_id, id),
    FOREIGN KEY(organization_id, supplier_id) REFERENCES industrial.suppliers (organization_id, id),
    UNIQUE (organization_id, campaign_id, supplier_id),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.conversations (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    participant_id VARCHAR(100) NOT NULL,
    status VARCHAR(20) NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, participant_id) REFERENCES industrial.campaign_suppliers (organization_id, id),
    UNIQUE (organization_id, participant_id),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.messages (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    conversation_id VARCHAR(100) NOT NULL,
    sender VARCHAR(10) NOT NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, conversation_id) REFERENCES industrial.conversations (organization_id, id),
    CHECK (sender IN ('buyer', 'supplier')),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.quotations (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    participant_id VARCHAR(100) NOT NULL,
    reference VARCHAR(100) NOT NULL,
    available NUMERIC(20, 6) NOT NULL,
    unit_price NUMERIC(16, 2) NOT NULL,
    freight NUMERIC(16, 2) NOT NULL,
    currency VARCHAR(3) NOT NULL,
    delivery_date DATE NOT NULL,
    terms JSONB NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, participant_id) REFERENCES industrial.campaign_suppliers (organization_id, id),
    UNIQUE (organization_id, participant_id, reference),
    CHECK (available >= 0 AND unit_price >= 0 AND freight >= 0 AND currency = 'TRY'),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.purchase_drafts (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    quote_id VARCHAR(100) NOT NULL,
    quantity NUMERIC(20, 6) NOT NULL,
    unit_price NUMERIC(16, 2) NOT NULL,
    freight NUMERIC(16, 2) NOT NULL,
    tax NUMERIC(16, 2) NOT NULL,
    total NUMERIC(16, 2) NOT NULL,
    status VARCHAR(10) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    FOREIGN KEY(organization_id, quote_id) REFERENCES industrial.quotations (organization_id, id),
    CHECK (quantity > 0 AND unit_price >= 0 AND freight >= 0 AND tax >= 0 AND total = round(quantity * unit_price, 2) + freight + tax),
    CHECK (status IN ('draft', 'ordered', 'received')),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
    """CREATE TABLE industrial.ai_usage (
    organization_id UUID NOT NULL,
    id VARCHAR(100) NOT NULL,
    provider VARCHAR(40) NOT NULL,
    model VARCHAR(120) NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    usd NUMERIC(18, 8) NOT NULL,
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (organization_id, id),
    CHECK (input_tokens >= 0 AND output_tokens >= 0 AND usd >= 0),
    FOREIGN KEY(organization_id) REFERENCES industrial.organizations (id)
)""",
)


def upgrade():
    for statement in DDL:
        op.execute(statement)
    for table in TABLES:
        protect(table)


def downgrade():
    require_empty(TABLES)
    for table in reversed(TABLES):
        op.drop_table(table, schema="industrial")

"""PostgreSQL catalog for the industrial API. Alembic owns physical schema changes."""

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData(schema="industrial")
quantity = Numeric(20, 6)
money = Numeric(16, 2)
timestamp = DateTime(timezone=True)


def field(name, type_, *, nullable=False):
    return Column(name, type_, nullable=nullable)


def owned(name, *columns):
    return Table(
        name,
        metadata,
        Column(
            "organization_id",
            Uuid(),
            ForeignKey("industrial.organizations.id"),
            primary_key=True,
        ),
        Column("id", String(100), primary_key=True),
        *columns,
    )


def tenant_fk(column, target):
    return ForeignKeyConstraint(
        ["organization_id", column],
        [f"industrial.{target}.organization_id", f"industrial.{target}.id"],
    )


def provenance():
    return (
        field("source", String(32)),
        field("synced_at", timestamp),
        Column("source_version", BigInteger, nullable=False, server_default="1"),
    )


organizations = Table(
    "organizations",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("slug", String(50), nullable=False, unique=True),
    field("name", String(150)),
    field("location", String(120)),
    field("as_of", Date),
    field("revision", BigInteger),
    field("updated_at", timestamp),
    Column("dataset", String, nullable=False, server_default="synthetic"),
)
users = Table(
    "users",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("username", String(80), nullable=False, unique=True),
    field("name", String(100)),
    field("password_hash", Text),
    field("active", Boolean),
    field("demo", Boolean),
)
memberships = Table(
    "memberships",
    metadata,
    Column(
        "organization_id",
        Uuid(),
        ForeignKey("industrial.organizations.id"),
        primary_key=True,
    ),
    Column("user_id", Uuid(), ForeignKey("industrial.users.id"), primary_key=True),
    field("role", String(10)),
    field("active", Boolean),
    CheckConstraint("role IN ('planner', 'viewer')"),
)
sessions = Table(
    "sessions",
    metadata,
    Column("digest", String(64), primary_key=True),
    field("organization_id", Uuid()),
    field("user_id", Uuid()),
    field("expires_at", timestamp),
    ForeignKeyConstraint(
        ["organization_id", "user_id"],
        ["industrial.memberships.organization_id", "industrial.memberships.user_id"],
    ),
)
rate_limits = Table(
    "rate_limits",
    metadata,
    Column("bucket", String(64), primary_key=True),
    field("hits", Integer),
    field("expires_at", timestamp),
)
erp_connections = owned(
    "erp_connections",
    field("status", String(15)),
    field("last_sync", timestamp, nullable=True),
    field("last_attempt", timestamp, nullable=True),
    field("report", JSONB),
    CheckConstraint("id IN ('synthetic', 'excel_csv', 'erp_live')"),
    CheckConstraint("status IN ('connected', 'disconnected', 'error')"),
)
suppliers = owned(
    "suppliers",
    field("name", String(150)),
    field("city", String(80)),
    field("category", String(80)),
    field("channel", String(40)),
    *provenance(),
)
supplier_performance = owned(
    "supplier_performance",
    field("supplier_id", String(100)),
    field("period_start", Date),
    field("period_end", Date),
    field("orders", Integer),
    field("on_time_percent", Numeric(5, 2), nullable=True),
    field("defect_percent", Numeric(5, 2), nullable=True),
    field("spend", money),
    *provenance(),
    tenant_fk("supplier_id", "suppliers"),
    UniqueConstraint("organization_id", "supplier_id", "period_start", "period_end"),
    CheckConstraint("period_end >= period_start AND orders >= 0 AND spend >= 0"),
    CheckConstraint(
        "on_time_percent BETWEEN 0 AND 100 AND defect_percent BETWEEN 0 AND 100"
    ),
)
materials = owned(
    "materials",
    field("sku", String(80)),
    field("name", String(180)),
    field("category", String(80)),
    field("unit", String(12)),
    field("specification", String(240)),
    field("production_line", String(120)),
    field("supplier_id", String(100), nullable=True),
    field("lead_days", Integer),
    field("lead_unit", String(10)),
    field("safety", quantity),
    field("target_days", Integer),
    field("minimum_order", quantity),
    field("pack_size", quantity),
    field("previous_price", money),
    field("current_price", money),
    *provenance(),
    tenant_fk("supplier_id", "suppliers"),
    UniqueConstraint("organization_id", "sku"),
    CheckConstraint(
        "unit IN ('adet', 'ton', 'm') AND lead_unit IN ('calendar', 'business')"
    ),
    CheckConstraint("lead_days BETWEEN 1 AND 60 AND target_days BETWEEN 1 AND 90"),
    CheckConstraint(
        "safety >= 0 AND minimum_order >= 0 AND pack_size > 0 AND previous_price >= 0 AND current_price >= 0"
    ),
)
inventory = owned(
    "inventory",
    field("as_of", Date),
    field("on_hand", quantity),
    field("reserved", quantity),
    *provenance(),
    tenant_fk("id", "materials"),
    CheckConstraint("on_hand >= 0 AND reserved BETWEEN 0 AND on_hand"),
)
stock_movements = owned(
    "stock_movements",
    field("material_id", String(100)),
    field("date", Date),
    field("kind", String(12)),
    field("quantity", quantity),
    *provenance(),
    tenant_fk("material_id", "materials"),
    CheckConstraint(
        "(kind = 'consumption' AND quantity < 0) OR (kind = 'receipt' AND quantity > 0) OR (kind = 'adjustment' AND quantity <> 0)"
    ),
)
open_purchase_orders = owned(
    "open_purchase_orders",
    field("material_id", String(100)),
    field("remaining", quantity),
    field("due_date", Date),
    *provenance(),
    tenant_fk("material_id", "materials"),
    CheckConstraint("remaining > 0"),
    UniqueConstraint("organization_id", "material_id", "id"),
)
expected_arrivals = owned(
    "expected_arrivals",
    field("material_id", String(100)),
    field("order_id", String(100), nullable=True),
    field("date", Date),
    field("quantity", quantity),
    *provenance(),
    tenant_fk("material_id", "materials"),
    ForeignKeyConstraint(
        ["organization_id", "material_id", "order_id"],
        [
            "industrial.open_purchase_orders.organization_id",
            "industrial.open_purchase_orders.material_id",
            "industrial.open_purchase_orders.id",
        ],
    ),
    CheckConstraint("quantity > 0"),
)
production_requirements = owned(
    "production_requirements",
    field("material_id", String(100)),
    field("date", Date),
    field("quantity", quantity),
    field("reserved", quantity),
    field("kind", String(12)),
    *provenance(),
    tenant_fk("material_id", "materials"),
    CheckConstraint(
        "quantity > 0 AND reserved BETWEEN 0 AND quantity AND kind IN ('covered', 'incremental')"
    ),
)
stock_forecasts = owned(
    "stock_forecasts",
    field("as_of", Date),
    field("model_version", String(30)),
    field("result", JSONB),
    field("computed_at", timestamp),
    tenant_fk("id", "materials"),
)
recommendations = owned(
    "recommendations",
    field("material_id", String(100)),
    field("kind", String(32)),
    field("active", Boolean),
    field("evidence", JSONB),
    field("created_at", timestamp),
    field("updated_at", timestamp),
    tenant_fk("material_id", "stock_forecasts"),
    UniqueConstraint("organization_id", "material_id", "kind"),
)
documents = owned(
    "documents",
    field("supplier_id", String(100), nullable=True),
    field("kind", String(80)),
    field("reference", String(100)),
    field("date", Date),
    field("status", String(12)),
    field("summary", String(240)),
    *provenance(),
    tenant_fk("supplier_id", "suppliers"),
    UniqueConstraint("organization_id", "source", "reference"),
    CheckConstraint("status IN ('available', 'review', 'approved')"),
)
purchase_records = owned(
    "purchase_records",
    field("material_id", String(100)),
    field("supplier_id", String(100)),
    field("date", Date),
    field("quantity", quantity),
    field("unit_price", money),
    field("total", money),
    field("currency", String(3)),
    *provenance(),
    tenant_fk("material_id", "materials"),
    tenant_fk("supplier_id", "suppliers"),
    CheckConstraint(
        "quantity > 0 AND unit_price >= 0 AND total = round(quantity * unit_price, 2) AND currency = 'TRY'"
    ),
)
audit_logs = owned(
    "audit_logs",
    field("actor_id", Uuid()),
    field("action", String(40)),
    field("outcome", String(12)),
    field("occurred_at", timestamp),
    field("summary", JSONB),
    ForeignKeyConstraint(
        ["organization_id", "actor_id"],
        ["industrial.memberships.organization_id", "industrial.memberships.user_id"],
    ),
)
command_receipts = owned(
    "command_receipts",
    field("fingerprint", String(64)),
    field("revision", BigInteger),
    field("created_at", timestamp),
)

purchase_requests = owned(
    "purchase_requests",
    field("material_id", String(100)),
    field("quantity", quantity),
    field("deadline", Date),
    field("destination", String(120)),
    field("required_certificate", String(80)),
    field("created_at", timestamp),
    tenant_fk("material_id", "materials"),
    CheckConstraint("quantity > 0"),
)
rfq_campaigns = owned(
    "rfq_campaigns",
    field("request_id", String(100)),
    field("status", String(20)),
    field("created_at", timestamp),
    Column("lane", String, nullable=False, server_default="search"),
    Column("revision", BigInteger, nullable=False, server_default="1"),
    Column("version", BigInteger, nullable=False, server_default="1"),
    tenant_fk("request_id", "purchase_requests"),
    UniqueConstraint("organization_id", "request_id"),
    CheckConstraint("status IN ('draft','awaiting_approval','approved','running','paused','reapproval_required','ready_for_evaluation','cancelled','failed','completed')"),
)
campaign_suppliers = owned(
    "campaign_suppliers",
    field("campaign_id", String(100)),
    field("supplier_id", String(100)),
    tenant_fk("campaign_id", "rfq_campaigns"),
    tenant_fk("supplier_id", "suppliers"),
    UniqueConstraint("organization_id", "campaign_id", "supplier_id"),
)
conversations = owned(
    "conversations",
    field("participant_id", String(100)),
    field("status", String(20)),
    field("updated_at", timestamp),
    tenant_fk("participant_id", "campaign_suppliers"),
    UniqueConstraint("organization_id", "participant_id"),
)
messages = owned(
    "messages",
    field("conversation_id", String(100)),
    field("sender", String(10)),
    field("body", Text),
    field("created_at", timestamp),
    tenant_fk("conversation_id", "conversations"),
    CheckConstraint("sender IN ('buyer', 'supplier')"),
)
quotations = owned(
    "quotations",
    field("participant_id", String(100)),
    field("reference", String(100)),
    field("available", quantity),
    field("unit_price", money),
    field("freight", money),
    field("currency", String(3)),
    field("delivery_date", Date),
    field("terms", JSONB),
    field("created_at", timestamp),
    tenant_fk("participant_id", "campaign_suppliers"),
    UniqueConstraint("organization_id", "participant_id", "reference"),
    CheckConstraint(
        "available >= 0 AND unit_price >= 0 AND freight >= 0 AND currency = 'TRY'"
    ),
)
purchase_drafts = owned(
    "purchase_drafts",
    field("quote_id", String(100)),
    field("quantity", quantity),
    field("unit_price", money),
    field("freight", money),
    field("tax", money),
    field("total", money),
    field("status", String(10)),
    field("created_at", timestamp),
    tenant_fk("quote_id", "quotations"),
    CheckConstraint(
        "quantity > 0 AND unit_price >= 0 AND freight >= 0 AND tax >= 0 AND total = round(quantity * unit_price, 2) + freight + tax"
    ),
    CheckConstraint("status IN ('draft', 'ordered', 'received')"),
)
ai_usage = owned(
    "ai_usage",
    field("provider", String(40)),
    field("model", String(120)),
    field("input_tokens", Integer),
    field("output_tokens", Integer),
    field("usd", Numeric(18, 8)),
    field("occurred_at", timestamp),
    CheckConstraint("input_tokens >= 0 AND output_tokens >= 0 AND usd >= 0"),
)

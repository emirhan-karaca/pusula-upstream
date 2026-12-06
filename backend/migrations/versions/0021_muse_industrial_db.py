"""Create tenant-scoped Muse 5+1 supplier offer and recommendation tables in industrial schema."""

from __future__ import annotations

from alembic import op

from migrations.tenant_policies import protect, require_empty

revision = "0021_muse_industrial_db"
down_revision = "0020_live_model_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE industrial.muse_supplier_offers (
            organization_id UUID NOT NULL,
            supplier_id VARCHAR(100) NOT NULL,
            material_id VARCHAR(100) NOT NULL,
            unit_price NUMERIC(16, 2) NULL,
            vade_gun INTEGER NOT NULL DEFAULT 30,
            delivery_days INTEGER NOT NULL DEFAULT 5,
            stock_qty NUMERIC(20, 6) NOT NULL DEFAULT 0,
            moq_qty NUMERIC(20, 6) NOT NULL DEFAULT 100,
            service_radius_km INTEGER NOT NULL DEFAULT 500,
            invoice_updated_at TIMESTAMPTZ NULL,
            cooldown_until TIMESTAMPTZ NULL,
            stockout_count INTEGER NOT NULL DEFAULT 0,
            source VARCHAR(32) NOT NULL DEFAULT 'erp_history',
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (organization_id, supplier_id, material_id),
            FOREIGN KEY (organization_id)
                REFERENCES industrial.organizations (id),
            FOREIGN KEY (organization_id, supplier_id)
                REFERENCES industrial.suppliers (organization_id, id) ON DELETE CASCADE,
            FOREIGN KEY (organization_id, material_id)
                REFERENCES industrial.materials (organization_id, id) ON DELETE CASCADE,
            CHECK (
                vade_gun >= 0
                AND delivery_days >= 1
                AND stock_qty >= 0
                AND moq_qty >= 0
                AND service_radius_km >= 10
                AND stockout_count >= 0
                AND (unit_price IS NULL OR unit_price >= 0)
            )
        );

        CREATE INDEX ix_muse_supplier_offers_mat
            ON industrial.muse_supplier_offers (organization_id, material_id, invoice_updated_at DESC);

        CREATE TABLE industrial.muse_recommendations (
            organization_id UUID NOT NULL,
            id VARCHAR(100) NOT NULL,
            request_id VARCHAR(100) NOT NULL,
            material_id VARCHAR(100) NOT NULL,
            supplier_id VARCHAR(100) NOT NULL,
            slot_type VARCHAR(16) NOT NULL,
            probability_pct NUMERIC(6, 2) NOT NULL,
            requested_qty NUMERIC(20, 6) NOT NULL,
            quoted_unit_price NUMERIC(16, 2) NULL,
            effective_price NUMERIC(16, 2) NULL,
            vade_gun INTEGER NOT NULL DEFAULT 30,
            delivery_days INTEGER NOT NULL DEFAULT 5,
            in_stock BOOLEAN NOT NULL DEFAULT TRUE,
            status VARCHAR(20) NOT NULL DEFAULT 'quoted',
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (organization_id, id),
            FOREIGN KEY (organization_id)
                REFERENCES industrial.organizations (id),
            FOREIGN KEY (organization_id, supplier_id)
                REFERENCES industrial.suppliers (organization_id, id) ON DELETE CASCADE,
            FOREIGN KEY (organization_id, material_id)
                REFERENCES industrial.materials (organization_id, id) ON DELETE CASCADE,
            CHECK (slot_type IN ('db', 'kesif')),
            CHECK (status IN ('quoted', 'stockout', 'accepted')),
            CHECK (probability_pct BETWEEN 0 AND 100 AND requested_qty > 0)
        );

        CREATE INDEX ix_muse_recommendations_org_created
            ON industrial.muse_recommendations (organization_id, created_at DESC);
    """)
    protect("muse_supplier_offers", write=True)
    protect("muse_recommendations", write=True)


def downgrade() -> None:
    require_empty(("muse_recommendations", "muse_supplier_offers"))
    op.execute("""
        DROP TABLE IF EXISTS industrial.muse_recommendations;
        DROP TABLE IF EXISTS industrial.muse_supplier_offers;
    """)

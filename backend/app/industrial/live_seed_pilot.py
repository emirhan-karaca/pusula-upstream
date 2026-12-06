"""Idempotently seed Demirtaş Makina San. A.Ş. as a live pilot organization into Pusula's industrial.* DB."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import URL, create_engine, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.industrial import tables as tbl
from app.industrial.contracts import SyncReport
from app.industrial.directory_seed import seed_directory
from app.industrial.ingestion import persist_batch
from app.industrial.muse_marketplace import _categories_match
from app.industrial.store import now
from app.industrial.sync import save_status
from app.industrial.synthetic_erp import DEFAULT_FEED, batch_for, read_feed


def _stable_id(key: str):
    return uuid5(NAMESPACE_URL, f"pusula-industrial-live-v1:{key}")


def _absent(conn, table, values):
    conn.execute(insert(table).values(**values).on_conflict_do_nothing())


def _resolve_owner_url() -> URL | str:
    env_url = os.environ.get("PUSULA_PILOT_OWNER_DATABASE_URL")
    if env_url:
        return env_url
    secret_path = Path("/run/secrets/pg_admin")
    if not secret_path.exists():
        raise RuntimeError(
            "PUSULA_PILOT_OWNER_DATABASE_URL veya /run/secrets/pg_admin bulunamadı."
        )
    password = secret_path.read_text(encoding="utf-8").strip()
    return URL.create(
        "postgresql+psycopg",
        username="pusula_owner",
        password=password,
        host=os.environ.get("PUSULA_PG_HOST", "postgres"),
        port=int(os.environ.get("PUSULA_PG_PORT", "5432")),
        database=os.environ.get("PUSULA_PG_DB", "pusula"),
    )


def _seed_initial_muse_offers(conn, org_id, company: dict) -> int:
    existing_cnt = conn.scalar(
        text(
            "SELECT count(*) FROM industrial.muse_supplier_offers WHERE organization_id = :org"
        ),
        {"org": org_id},
    )
    if existing_cnt and existing_cnt > 0:
        return 0

    materials = company["materials"]
    suppliers = company["suppliers"]
    perf_map = {p["supplier_id"]: p for p in company.get("performance", [])}
    now_dt = datetime.now(UTC)
    inserted = 0

    for mat in materials:
        mid = mat["id"]
        incumbent = mat["supplier_id"]
        base_price = float(mat["current_price"])
        lead_days = max(1, int(mat.get("lead_days", 5)))
        moq_qty = float(mat.get("minimum_order", 100))

        primary = [
            s
            for s in suppliers
            if s["id"] == incumbent
            or _categories_match(mat["category"], s.get("category"), None)
        ]
        if len(primary) < 12:
            extras = [s for s in suppliers if s not in primary][: 12 - len(primary)]
            pool = primary + extras
        else:
            pool = primary

        for s in pool:
            sid = s["id"]
            h_bytes = sha256(f"{mid}:{sid}".encode("utf-8")).digest()
            h_int = int.from_bytes(h_bytes[:4], "big")
            # Incumbent + ~55% of pool get fresh ERP/invoice price rows; remaining ~45% stay unpriced for +1 Keşif
            include_price = sid == incumbent or (h_int % 100) < 55
            if not include_price:
                continue

            variance = 1.0 if sid == incumbent else 0.90 + ((h_int % 20) / 100.0)
            unit_price = round(base_price * variance, 2)
            vade_choices = (15, 30, 45, 60)
            vade_gun = 45 if sid == incumbent else vade_choices[(h_int >> 4) % len(vade_choices)]
            dlv_days = max(1, lead_days + ((h_int >> 6) % 5) - 2)
            stock_qty = round(max(moq_qty * 2.5, 300.0 + float((h_int >> 8) % 1500)), 1)
            age_days = 3 + ((h_int >> 12) % 35)
            inv_at = now_dt - timedelta(days=age_days)
            p_info = perf_map.get(sid)
            src = "erp_contract" if sid == incumbent else ("perf_history" if p_info else "erp_invoice")

            conn.execute(
                text("""
                    INSERT INTO industrial.muse_supplier_offers (
                        organization_id, supplier_id, material_id, unit_price,
                        vade_gun, delivery_days, stock_qty, moq_qty, service_radius_km,
                        invoice_updated_at, cooldown_until, stockout_count, source, updated_at
                    ) VALUES (
                        :org, :sid, :mid, :price,
                        :vade, :dlv, :stock, :moq, 700,
                        :inv_at, NULL, 0, :src, :now_dt
                    )
                    ON CONFLICT (organization_id, supplier_id, material_id) DO NOTHING
                """),
                {
                    "org": org_id,
                    "sid": sid,
                    "mid": mid,
                    "price": unit_price,
                    "vade": vade_gun,
                    "dlv": dlv_days,
                    "stock": stock_qty,
                    "moq": moq_qty,
                    "inv_at": inv_at,
                    "src": src,
                    "now_dt": now_dt,
                },
            )
            inserted += 1
    return inserted


def seed_live_pilot(
    owner_url: URL | str | None = None,
    *,
    password: str | None = None,
    feed_path: Path = DEFAULT_FEED,
) -> dict[str, object]:
    url = owner_url or _resolve_owner_url()
    secret = password or os.environ.get("PUSULA_PILOT_PASSWORD")
    if not secret:
        raise ValueError("PUSULA_PILOT_PASSWORD ortam değişkeni veya password parametresi gerekli.")
    if not 16 <= len(secret.encode("utf-8")) <= 72:
        raise ValueError("Canlı pilot parolası 16-72 bayt arasında olmalı.")

    companies = read_feed(feed_path)
    company = next(c for c in companies if c["company"]["slug"] == "demirtas")

    slug = "demirtas"
    username = "demirtas"
    display_name = "Murat Kaya"
    org_id = _stable_id(f"org:{slug}")
    user_id = _stable_id(f"user:{username}")
    at = now()

    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(4817202499)"))
            comp_vals = dict(company["company"])
            comp_vals["as_of"] = date.fromisoformat(comp_vals["as_of"])
            comp_vals["dataset"] = "live"

            _absent(
                conn,
                tbl.organizations,
                dict(comp_vals, id=org_id, updated_at=at, revision=0),
            )

            existing_org = (
                conn.execute(
                    select(tbl.organizations)
                    .where(tbl.organizations.c.slug == slug)
                    .with_for_update()
                )
                .mappings()
                .one()
            )
            org_id = existing_org["id"]
            if existing_org["dataset"] != "live":
                conn.execute(
                    update(tbl.organizations)
                    .where(tbl.organizations.c.id == org_id)
                    .values(dataset="live")
                )

            existing_uid = conn.scalar(
                select(tbl.users.c.id).where(tbl.users.c.username == username)
            )
            if not existing_uid:
                pw_hash = conn.scalar(
                    text("SELECT industrial.crypt(:secret, industrial.gen_salt('bf', 12))"),
                    {"secret": secret},
                )
                _absent(
                    conn,
                    tbl.users,
                    dict(
                        id=user_id,
                        username=username,
                        name=display_name,
                        password_hash=pw_hash,
                        active=True,
                        demo=False,
                    ),
                )
                existing_uid = user_id

            _absent(
                conn,
                tbl.memberships,
                dict(
                    user_id=existing_uid,
                    organization_id=org_id,
                    role="planner",
                    active=True,
                ),
            )

            if existing_org["revision"] == 0:
                provenance = dict(organization_id=org_id, source="excel_csv", synced_at=at)
                for table, key in (
                    (tbl.suppliers, "suppliers"),
                    (tbl.supplier_performance, "performance"),
                ):
                    for row in company[key]:
                        r = dict(row)
                        for f in ("period_start", "period_end"):
                            if f in r:
                                r[f] = date.fromisoformat(r[f])
                        _absent(conn, table, r | provenance)

                org_for_batch = dict(existing_org, dataset="live")
                changes = persist_batch(conn, org_for_batch, batch_for(company), "excel_csv")

                for row in company["documents"]:
                    _absent(
                        conn,
                        tbl.documents,
                        row | provenance | {"date": date.fromisoformat(row["date"])},
                    )
                for row in company["purchases"]:
                    total = (
                        Decimal(row["quantity"]) * Decimal(row["unit_price"])
                    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    _absent(
                        conn,
                        tbl.purchase_records,
                        row
                        | provenance
                        | {
                            "date": date.fromisoformat(row["date"]),
                            "total": total,
                            "currency": "TRY",
                        },
                    )

                req_row = company["campaign"].copy()
                candidates = req_row.pop("candidate_ids")
                cid = req_row["id"]
                req_row["deadline"] = date.fromisoformat(req_row["deadline"])
                _absent(
                    conn,
                    tbl.purchase_requests,
                    req_row | {"organization_id": org_id, "created_at": at},
                )
                _absent(
                    conn,
                    tbl.rfq_campaigns,
                    dict(
                        id=cid,
                        organization_id=org_id,
                        request_id=cid,
                        status="draft",
                        lane="search",
                        created_at=at,
                    ),
                )
                for idx, cand in enumerate(candidates, 1):
                    _absent(
                        conn,
                        tbl.campaign_suppliers,
                        dict(
                            id=f"{cid}:{cand}",
                            organization_id=org_id,
                            campaign_id=cid,
                            supplier_id=cand,
                        ),
                    )
                save_status(conn, org_id, "excel_csv", SyncReport(changes=changes))
                seed_directory(conn, org_id, company)
                conn.execute(
                    update(tbl.organizations)
                    .where(tbl.organizations.c.id == org_id)
                    .values(revision=1, updated_at=at)
                )

            offers_seeded = _seed_initial_muse_offers(conn, org_id, company)
            return {
                "organization_id": str(org_id),
                "slug": slug,
                "username": username,
                "dataset": "live",
                "materials": len(company["materials"]),
                "suppliers": len(company["suppliers"]),
                "muse_offers_seeded": offers_seeded,
            }
    finally:
        engine.dispose()


if __name__ == "__main__":
    summary = seed_live_pilot()
    print("Canlı pilot kurum hazır:", summary)

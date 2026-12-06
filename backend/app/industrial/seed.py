from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from secrets import token_urlsafe
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import create_engine, select, text, update
from sqlalchemy.dialects.postgresql import insert

from app.industrial import tables as tbl
from app.industrial.contracts import SyncReport
from app.industrial.directory_seed import seed_directory
from app.industrial.ingestion import persist_batch
from app.industrial.simulator_seed import seed_mailboxes
from app.industrial.store import now
from app.industrial.sync import save_status
from app.industrial.synthetic_erp import DEFAULT_FEED, batch_for, read_feed


def stable_id(key: str):
    return uuid5(NAMESPACE_URL, f"pusula-industrial-v2:{key}")


def absent(conn, table, values):
    conn.execute(insert(table).values(**values).on_conflict_do_nothing())


def seed(
    url: str, passwords: dict[str, str], path: Path = DEFAULT_FEED, *, simulator_seed: str | None = None
) -> dict[str, dict]:
    engine = create_engine(url, hide_parameters=True)
    private_seed = simulator_seed or token_urlsafe(32)
    summaries = {}
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(4817202465)"))
            for company in read_feed(path):
                values = dict(company["company"])
                slug = values["slug"]
                org_id = stable_id(slug)
                at = now()
                values["as_of"] = date.fromisoformat(values["as_of"])
                absent(
                    conn,
                    tbl.organizations,
                    dict(values, id=org_id, updated_at=at, revision=0),
                )
                demo_users = (
                    [
                        ("demirtas", "Murat Kaya", "planner"),
                        ("demirtas-viewer", "Elif Yılmaz", "viewer"),
                    ]
                    if slug == "demirtas"
                    else [("atlas", "Derya Koç", "planner")]
                )
                for username, name, role in demo_users:
                    user_id = stable_id(username + ":user")
                    if not conn.scalar(
                        select(tbl.users.c.id).where(tbl.users.c.id == user_id)
                    ):
                        password = passwords[username]
                        if not 16 <= len(password.encode()) <= 72:
                            raise ValueError("Demo passwords require 16 to 72 bytes")
                        password_hash = conn.scalar(
                            text(
                                "SELECT industrial.crypt(:secret, industrial.gen_salt('bf', 11))"
                            ),
                            {"secret": password},
                        )
                        absent(
                            conn,
                            tbl.users,
                            dict(
                                id=user_id,
                                username=username,
                                name=name,
                                password_hash=password_hash,
                                demo=True,
                                active=True,
                            ),
                        )
                    absent(
                        conn,
                        tbl.memberships,
                        dict(
                            user_id=user_id,
                            organization_id=org_id,
                            role=role,
                            active=True,
                        ),
                    )

                org = (
                    conn.execute(
                        select(tbl.organizations)
                        .where(tbl.organizations.c.id == org_id)
                        .with_for_update()
                    )
                    .mappings()
                    .one()
                )
                if org["revision"] > 0:
                    seed_directory(conn, org_id, company)
                    seed_mailboxes(conn, org_id, company, private_seed)
                    summaries[slug] = {"seeded": False, "revision": org["revision"]}
                    continue

                provenance = dict(
                    organization_id=org_id, source="synthetic", synced_at=at
                )
                for input_name, table in (
                    ("suppliers", tbl.suppliers),
                    ("performance", tbl.supplier_performance),
                ):
                    for row in company[input_name]:
                        row = dict(row)
                        for field in ("period_start", "period_end"):
                            if field in row:
                                row[field] = date.fromisoformat(row[field])
                        absent(conn, table, row | provenance)

                changes = persist_batch(conn, org, batch_for(company), "synthetic")
                for row in company["documents"]:
                    absent(
                        conn,
                        tbl.documents,
                        row | provenance | {"date": date.fromisoformat(row["date"])},
                    )
                for row in company["purchases"]:
                    total = (
                        Decimal(row["quantity"]) * Decimal(row["unit_price"])
                    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    absent(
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
                request = company["campaign"].copy()
                candidates = request.pop("candidate_ids")
                campaign_id = request["id"]
                request["deadline"] = date.fromisoformat(request["deadline"])
                absent(
                    conn,
                    tbl.purchase_requests,
                    request | {"organization_id": org_id, "created_at": at},
                )
                absent(
                    conn,
                    tbl.rfq_campaigns,
                    dict(
                        id=campaign_id,
                        organization_id=org_id,
                        request_id=campaign_id,
                        status="awaiting_approval",
                        created_at=at,
                    ),
                )
                for candidate in candidates:
                    absent(
                        conn,
                        tbl.campaign_suppliers,
                        dict(
                            id=f"{campaign_id}:{candidate}",
                            organization_id=org_id,
                            campaign_id=campaign_id,
                            supplier_id=candidate,
                        ),
                    )
                save_status(conn, org_id, "synthetic", SyncReport(changes=changes))
                seed_directory(conn, org_id, company)
                seed_mailboxes(conn, org_id, company, private_seed)
                conn.execute(
                    update(tbl.organizations)
                    .where(tbl.organizations.c.id == org_id)
                    .values(revision=1, updated_at=at)
                )
                summaries[slug] = {
                    "seeded": True,
                    "movements": changes["stock_movements"],
                    "materials": changes["materials"],
                    "campaignSuppliers": len(candidates),
                }
    finally:
        engine.dispose()
    return summaries

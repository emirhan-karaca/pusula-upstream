"""Present tenant-scoped persisted data using the industrial frontend contract."""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import desc, select, text
from sqlalchemy.engine import Connection

from app.industrial import tables as tbl
from app.industrial.contracts import (
    ConnectionStatus,
    ForecastPoint,
    Foundation,
    IncomingStock,
    InventoryForecast,
    MaterialView,
    Recommendation,
    StockView,
    Workspace,
)
from app.industrial.forecast import HISTORY_DAYS, Forecast
from app.industrial.outreach_reader import outreach_counts
from app.industrial.store import Identity, records_for, rows_for

SOURCE_NAMES = {
    "synthetic": "Sentetik ERP",
    "excel_csv": "Excel / CSV",
    "erp_live": "ERP bağlantısı",
    "muse_quote": "Muse 5+1 Teklif",
}
ISTANBUL = ZoneInfo("Europe/Istanbul")
DATETIME_MIN = datetime.min.replace(tzinfo=UTC)
BUSINESS_EVENTS = {
    "discovery.finished": ("sourcing", "done", "Kampanya için tedarikçi adaylarını belirledim."),
    "conversation.awaiting_response": ("sourcing", "work", "Sentetik kanaldan tedarikçilere bilgi talepleri gönderdim."),
    "conversation.response_received": ("sourcing", "work", "Tedarikçi yanıtlarını aldım. Görüşme geçmişi açık."),
    "conversation.human_review_required": ("sourcing", "need", "Bazı görüşmeler yetkili bir planlamacının kararını bekliyor."),
    "conversation.not_eligible": ("sourcing", "work", "Kampanya koşullarını karşılamayan görüşmeleri liste dışında bıraktım."),
    "campaign.ready_for_evaluation": ("offers", "done", "Görüşmeler değerlendirilmeye hazır."),
    "review.resolved": ("sourcing", "done", "Bir görüşme için inceleme kararı kaydedildi."),
    "review.taken_over": ("sourcing", "done", "Bir görüşme planlamacıya devredildi."),
    "decision.offer_reviewed": ("offers", "done", "Bir teklif kaynaklarıyla birlikte incelendi."),
    "purchase.draft_created": ("offers", "done", "Seçtiğiniz teklif için satın alma taslağı kaydedildi."),
    "campaign.paused": ("sourcing", "need", "Kampanya duraklatıldı."),
    "campaign.reapproval_required": ("sourcing", "need", "Kampanyanın devamı için güncel kapsam onayı gerekiyor."),
    "campaign.cancelled": ("sourcing", "done", "Kampanya iptal edildi."),
}


def num(value):
    return None if value is None else float(value)


def cents(value: Decimal) -> int:
    return int(value * 100)


def connection_status(conn, actor, *, live=False):
    rows = records_for(conn, tbl.erp_connections, actor.organization_id)
    sources = ("excel_csv", "erp_live") if live else ("synthetic", "excel_csv")
    return [
        ConnectionStatus(
            id=source,
            status=rows[source]["status"] if source in rows else "disconnected",
            lastSync=rows[source]["last_sync"] if source in rows else None,
            lastAttempt=rows[source]["last_attempt"] if source in rows else None,
            report=rows[source]["report"] if source in rows else {},
        )
        for source in sources
    ]


def recommendations(conn, actor):
    return sorted(
        [
            Recommendation(
                id=row["id"],
                materialId=row["material_id"],
                kind=row["kind"],
                createdAt=row["created_at"],
                updatedAt=row["updated_at"],
                **{
                    **row["evidence"],
                    "source": display_source(row["evidence"]["source"]),
                },
            )
            for row in rows_for(conn, tbl.recommendations, actor.organization_id)
            if row["active"]
        ],
        key=lambda item: (item.level != "critical", item.materialId, item.kind),
    )


def display_source(keys: str) -> str:
    return " + ".join(SOURCE_NAMES[key] for key in keys.split(" + "))


def material_view(material, stock, calculated):
    result = Forecast.model_validate(calculated["result"])
    return MaterialView(
        id=material["id"],
        sku=material["sku"],
        name=material["name"],
        category=material["category"],
        unit=material["unit"],
        incumbentId=material["supplier_id"] or "unassigned",
        line=material["production_line"],
        specification=material["specification"],
        previousPrice=cents(material["previous_price"]),
        currentPrice=cents(material["current_price"]),
        source=display_source(" + ".join(result.sources) or stock["source"]),
        updatedAt=max(stock["synced_at"], calculated["computed_at"]),
        stock=StockView(
            onHand=num(stock["on_hand"] - stock["reserved"]),
            physical=num(stock["on_hand"]),
            reserved=num(stock["reserved"]),
            daily=num(result.daily),
            safety=num(material["safety"]),
            leadDays=material["lead_days"],
            leadUnit=material["lead_unit"],
            incoming=[
                IncomingStock(
                    date=receipt.date,
                    quantity=float(receipt.quantity),
                    source=receipt.reference,
                )
                for receipt in result.expected_arrivals
            ],
        ),
        forecast=InventoryForecast(
            asOf=result.as_of,
            method=result.method,
            confidence=result.confidence,
            historyDays=result.history_days,
            leadDate=result.lead_date,
            leadCalendarDays=result.lead_calendar_days,
            baseDays=result.base_days,
            coverDays=result.cover_days,
            safetyDays=result.safety_days,
            safetyDate=result.safety_date,
            reorderPoint=num(result.reorder_point),
            reorderDate=result.reorder_date,
            outDate=result.out_date,
            physicalOutDate=result.physical_out_date,
            suggested=num(result.suggested),
            weekly=num(result.weekly),
            lowDays=result.earliest_out_days,
            highDays=result.latest_out_days,
            level=result.level,
            points=[
                ForecastPoint(
                    date=point.date,
                    expected=float(point.expected),
                    lower=float(point.lower),
                    upper=float(point.upper),
                )
                for point in result.points
            ],
        ),
    )


def material_detail(conn: Connection, actor: Identity, identifier: str):
    org_id = actor.organization_id
    row = (
        conn.execute(
            select(tbl.materials)
            .where(
                tbl.materials.c.organization_id == org_id,
                (tbl.materials.c.id == identifier)
                | (tbl.materials.c.sku == identifier),
            )
            .order_by((tbl.materials.c.id == identifier).desc())
            .limit(1)
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        return None
    stock = (
        conn.execute(
            select(tbl.inventory).where(
                tbl.inventory.c.organization_id == org_id,
                tbl.inventory.c.id == row["id"],
            )
        )
        .mappings()
        .one_or_none()
    )
    forecast_data = (
        conn.execute(
            select(tbl.stock_forecasts).where(
                tbl.stock_forecasts.c.organization_id == org_id,
                tbl.stock_forecasts.c.id == row["id"],
            )
        )
        .mappings()
        .one_or_none()
    )
    return material_view(row, stock, forecast_data) if stock and forecast_data else None


def supplier_views(conn, org_id, purchase_rows):
    history = {
        row["supplier_id"]: row
        for row in sorted(rows_for(conn, tbl.supplier_performance, org_id), key=lambda row: row["period_end"])
    }
    totals = defaultdict(Decimal)
    shares = defaultdict(lambda: defaultdict(Decimal))
    for purchase in purchase_rows:
        amount = purchase["total"]
        material = purchase["material_id"]
        totals[material] += amount
        shares[purchase["supplier_id"]][material] += amount
    for row in sorted(
        rows_for(conn, tbl.suppliers, org_id), key=lambda item: item["name"]
    ):
        performance = history.get(row["id"])
        historic = None
        if performance:
            historic = {
                "since": str(performance["period_start"].year),
                "orders": performance["orders"],
                "onTime": num(performance["on_time_percent"]),
                "defects": num(performance["defect_percent"]),
                "spend": cents(performance["spend"]),
                "lead": "—",
                "returns": "—",
                "offers": 0,
                "contact": "—",
                "note": "",
            }
        exposure = [(amount, material) for material, amount in shares[row["id"]].items() if totals[material] > 0]
        largest = max(exposure, default=None)
        concentration = (
            {"materialId": largest[1], "percent": float(100 * largest[0] / totals[largest[1]])}
            if largest else None
        )
        yield {
            key: row[key] for key in ("id", "name", "city", "category", "channel")
        } | {"history": historic, "concentration": concentration}


def workspace(conn: Connection, actor: Identity) -> Workspace | None:
    org_id = actor.organization_id
    org = (
        conn.execute(select(tbl.organizations).where(tbl.organizations.c.id == org_id))
        .mappings()
        .one()
    )
    materials = records_for(conn, tbl.materials, org_id)
    stocks = records_for(conn, tbl.inventory, org_id)
    scores = records_for(conn, tbl.stock_forecasts, org_id)
    campaigns = rows_for(conn, tbl.rfq_campaigns, org_id)
    if not stocks or not campaigns:
        return None

    campaign = (
        max((row for row in campaigns if row["lane"] == "search"), key=lambda row: (row["created_at"], row["id"]))
        if org["dataset"] == "live" else min(campaigns, key=lambda item: item["id"])
    )
    requisition = records_for(conn, tbl.purchase_requests, org_id)[
        campaign["request_id"]
    ]
    movement_rows = sorted(
        rows_for(conn, tbl.stock_movements, org_id),
        key=lambda row: (row["date"], row["id"]),
    )
    purchase_rows = sorted(
        rows_for(conn, tbl.purchase_records, org_id),
        key=lambda row: (row["date"], row["id"]),
        reverse=True,
    )
    statuses = connection_status(conn, actor, live=org["dataset"] == "live")
    erp = max(statuses, key=lambda status: status.lastAttempt or DATETIME_MIN)
    suppliers = list(supplier_views(conn, org_id, purchase_rows))
    supplier_names = {row["id"]: row["name"] for row in suppliers}
    activity = (
        conn.execute(
            select(tbl.audit_logs)
            .where(tbl.audit_logs.c.organization_id == org_id)
            .order_by(desc(tbl.audit_logs.c.occurred_at))
            .limit(15)
        )
        .mappings()
        .all()
    )
    event_args = {"org": org_id, "campaign": campaign["id"]}
    campaign_cursor = conn.scalar(text("""
        SELECT max(id) FROM procurement.events WHERE organization_id=:org AND campaign_id=:campaign
    """), event_args) or 0
    campaign_events = conn.execute(text("""
        SELECT DISTINCT ON(kind) id,kind,occurred_at FROM procurement.events
        WHERE organization_id=:org AND campaign_id=:campaign AND kind=ANY(:kinds)
        ORDER BY kind,id DESC
    """), {**event_args, "kinds": list(BUSINESS_EVENTS)}).mappings()
    feed = []
    erp_outcomes = set()
    for row in activity:
        key = (row["action"], row["outcome"])
        if row["action"] not in SOURCE_NAMES or key in erp_outcomes:
            continue
        erp_outcomes.add(key)
        success = row["outcome"] == "success"
        feed.append((row["occurred_at"], {
            "id": row["id"], "screen": "erp", "kind": "done" if success else "need",
            "text": SOURCE_NAMES[row["action"]] + (" verisi doğrulandı." if success else " aktarımı reddedildi."),
        }))
    for event in campaign_events:
        screen, kind, message = BUSINESS_EVENTS[event["kind"]]
        feed.append((event["occurred_at"], {
            "id": f"campaign:{event['id']}", "screen": screen, "kind": kind, "text": message,
        }))
    feed.sort(key=lambda item: item[0], reverse=True)
    return Workspace(
        revision=org["revision"],
        asOf=org["as_of"],
        updatedAt=org["updated_at"],
        reporting={
            "priceFrom": (purchase_rows[-1]["date"] if purchase_rows else org["as_of"])
            if org["dataset"] == "live" else date(org["as_of"].year, 6, 1),
            "priceTo": (purchase_rows[0]["date"] if purchase_rows else org["as_of"])
            if org["dataset"] == "live" else date(org["as_of"].year, 11, 30),
            "historyMonths": 12,
        },
        company={
            "name": org["name"],
            "location": org["location"],
            "buyer": actor.display_name,
            "greeting": actor.display_name,
        },
        materials=[
            material_view(materials[key], stocks[key], scores[key])
            for key in sorted(
                stocks.keys() & scores.keys(),
                key=lambda key: (
                    key != requisition["material_id"],
                    materials[key]["sku"],
                ),
            )
        ],
        movements=[
            {
                "id": row["id"],
                "materialId": row["material_id"],
                "date": row["date"].isoformat(),
                "quantity": num(row["quantity"]),
                "source": SOURCE_NAMES[row["source"]],
                "kind": row["kind"],
            }
            for row in movement_rows
            if row["date"]
            >= stocks[row["material_id"]]["as_of"] - timedelta(days=HISTORY_DAYS)
        ],
        suppliers=suppliers,
        rfq={
            "id": campaign["id"],
            "materialId": requisition["material_id"],
            "quantity": num(requisition["quantity"]),
            "deadline": requisition["deadline"].isoformat(),
            "destination": requisition["destination"],
            "requiredCertificate": requisition["required_certificate"],
            "specification": materials[requisition["material_id"]]["specification"],
            "candidates": sorted(
                row["supplier_id"]
                for row in rows_for(conn, tbl.campaign_suppliers, org_id)
                if row["campaign_id"] == campaign["id"]
            ),
            "status": campaign["status"],
            "cursor": campaign_cursor,
            "conversations": [],
        },
        decision={
            "profile": "urgent",
            "weights": [0, 0, 0, 0, 0],
            "ranking": [],
            "recommendedId": None,
            "requestedInfo": [],
        },
        documents=[
            {
                "id": row["id"],
                "kind": row["kind"],
                "source": supplier_names.get(
                    row["supplier_id"], SOURCE_NAMES[row["source"]]
                ),
                "reference": row["reference"],
                "date": row["date"].isoformat(),
                "status": row["status"],
                "note": row["summary"],
                "transcript": None,
                "fields": [],
                "lines": [],
            }
            for row in rows_for(conn, tbl.documents, org_id)
        ],
        purchases=[
            {
                "id": row["id"],
                "date": row["date"].isoformat(),
                "materialId": row["material_id"],
                "supplierId": row["supplier_id"],
                "quantity": num(row["quantity"]),
                "price": cents(row["unit_price"]),
                "total": cents(row["total"]),
                "source": SOURCE_NAMES[row["source"]],
            }
            for row in purchase_rows
        ],
        erp={
            "name": SOURCE_NAMES[erp.id],
            "status": erp.status,
            "lastSync": erp.lastSync,
            "schedule": [],
            "readOnly": True,
            "movementCount": len(movement_rows),
            "purchaseCount": len(purchase_rows),
            "warnings": [
                "Son ERP denemesi başarısız. Önceki doğrulanmış kayıtlar kullanılıyor."
            ]
            if erp.status == "error"
            else [],
            "planned": ["Logo", "Mikro", "SAP Business One"],
        },
        activity=[dict(item, time=at.astimezone(ISTANBUL).strftime("%H:%M"), occurredAt=at.isoformat()) for at,item in feed[:15]],
        savings={
            "realized": 0,
            "potentialMonthly": 0,
            "source": "Ölçülmüş tasarruf verisi bekleniyor",
        },
        foundation=Foundation(
            outreach=outreach_counts(conn, org_id, campaign["id"]),
            dataset=org["dataset"],
            canSync=actor.access_role == "planner",
            connections=statuses,
            recommendations=recommendations(conn, actor),
        ),
    )

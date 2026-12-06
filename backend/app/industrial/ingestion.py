"""Validate a complete candidate state before atomically persisting ERP changes."""

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import insert, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from app.industrial import tables as tbl
from app.industrial.erp_contract import (
    RECORD_TYPES,
    Arrival,
    ERPBatch,
    Issue,
    ProductionNeed,
    RejectedBatch,
    StockMovement,
)
from app.industrial.forecast import VERSION, Forecast, forecast
from app.industrial.store import now, records_for, rows_for

RECORDS = tuple(
    (tbl.metadata.tables[f"{tbl.metadata.schema}.{collection}"], model)
    for collection, model in RECORD_TYPES.values()
)


def reject(code: str, field: str | None = None):
    raise RejectedBatch(Issue(code=code, field=field))


def partition(rows, key="material_id"):
    grouped = defaultdict(list)
    for row in rows:
        grouped[getattr(row, key)].append(row)
    return grouped


def merge(conn, org, batch, source, at):
    organization_id = org["id"]
    tables, writes, affected = {}, {}, set()
    for table, model in RECORDS:
        existing = records_for(conn, table, organization_id)
        changes = []
        ids = set()
        for item in getattr(batch, table.name):
            if item.id in ids:
                reject("duplicate_in_file", "id")
            ids.add(item.id)
            values = item.model_dump()
            previous = existing.get(item.id)
            if previous:
                if all(previous[key] == value for key, value in values.items()):
                    continue
                if org["dataset"] == "live" and previous["source"] != source:
                    reject("source_conflict", table.name)
                if table is tbl.stock_movements:
                    reject("conflicting_movement_id", "id")
                if table is tbl.purchase_records:
                    reject("conflicting_purchase_id", "id")
                if source == "synthetic" and previous["source"] == "excel_csv":
                    continue
                if table is tbl.inventory and values["as_of"] < previous["as_of"]:
                    if source == "synthetic":
                        continue
                    reject("older_stock_snapshot", "as_of")
            record = dict(
                values, organization_id=organization_id, source=source, synced_at=at,
                source_version=org["revision"] + 1,
            )
            if table is tbl.purchase_records:
                record["total"] = (item.quantity * item.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if record["total"] >= Decimal("1e14"):
                    reject("purchase_total_out_of_range", "quantity")
            changes.append(record)
            existing[item.id] = record
            if table not in (tbl.suppliers, tbl.purchase_records):
                affected.add(values.get("material_id", item.id))
        tables[table.name] = {
            key: model.model_validate(
                {field: val[field] for field in model.model_fields}
            )
            for key, val in existing.items()
        }
        writes[table.name] = changes
    return tables, writes, affected


def validate(conn, org, data):
    materials = data["materials"]
    inventory = data["inventory"]
    skus = [row.sku for row in materials.values()]
    if len(set(skus)) != len(skus):
        reject("duplicate_sku", "sku")
    suppliers = data["suppliers"]
    for material in materials.values():
        if material.supplier_id and material.supplier_id not in suppliers:
            reject("unknown_supplier", "supplier_id")
    for purchase in data["purchase_records"].values():
        if purchase.supplier_id not in suppliers:
            reject("unknown_supplier", "supplier_id")
        material = materials.get(purchase.material_id)
        if not material:
            reject("unknown_material", "material_id")
        if material.unit == "adet" and purchase.quantity % 1:
            reject("fractional_piece", "quantity")

    ordered = data["open_purchase_orders"]
    scheduled: Counter[str] = Counter()
    reserved: Counter[str] = Counter()
    for stock in inventory.values():
        material = materials.get(stock.id)
        if not material:
            reject("unknown_material", "id")
        if (
            not org["as_of"] - timedelta(days=365)
            <= stock.as_of
            <= org["as_of"] + timedelta(days=365)
        ):
            reject("stock_date_outside_window", "as_of")
        if material.unit == "adet" and any(
            value % 1
            for value in (
                stock.on_hand,
                stock.reserved,
                material.safety,
                material.minimum_order,
                material.pack_size,
            )
        ):
            reject("fractional_piece", "quantity")

    for table, key in (
        ("stock_movements", "quantity"),
        ("open_purchase_orders", "remaining"),
        ("expected_arrivals", "quantity"),
        ("production_requirements", "quantity"),
    ):
        for row in data[table].values():
            stock = inventory.get(row.material_id)
            if not stock:
                reject("unknown_material_or_balance", "material_id")
            if materials[row.material_id].unit == "adet" and getattr(row, key) % 1:
                reject("fractional_piece", key)
            effective = getattr(row, "due_date", None) or row.date
            if (
                not stock.as_of - timedelta(days=3650)
                <= effective
                <= stock.as_of + timedelta(days=365)
            ):
                reject("record_date_outside_window", "date")
            if isinstance(row, StockMovement) and effective >= stock.as_of:
                reject("movement_after_opening_balance", "date")
            if isinstance(row, Arrival) and row.order_id:
                order = ordered.get(row.order_id)
                if not order or order.material_id != row.material_id:
                    reject("unknown_order", "order_id")
                scheduled[row.order_id] += row.quantity
            if isinstance(row, ProductionNeed) and effective >= stock.as_of:
                reserved[row.material_id] += row.reserved
    if any(quantity > ordered[key].remaining for key, quantity in scheduled.items()):
        reject("arrivals_exceed_open_order", "quantity")
    if any(quantity > inventory[key].reserved for key, quantity in reserved.items()):
        reject("planned_reservations_exceed_stock", "reserved")


def recommended_actions(result: Forecast, source: str):
    items = {}
    if result.confidence == "insufficient":
        items["history"] = (
            "warning",
            "Geçmiş tüketim verisini doğrulayın ve ERP kapsamını genişletin.",
            f"{result.history_days} geçmiş gün değerlendirildi. Güvenilir tüketim tahmini üretilemedi.",
        )
    elif result.lead_risk:
        items["stockout"] = (
            "critical",
            "Satın alma sürecini bugün başlatın ve daha kısa termin arayın.",
            f"Kullanılabilir stok {result.cover_days} günde bitebilir. Yeni teslim için {result.lead_calendar_days} takvim günü gerekiyor.",
        )
    elif result.safety_date is not None and result.safety_date < result.lead_date:
        items["safety"] = (
            "warning",
            "Güvenlik stoğunu korumak için erken tedarik planlayın.",
            f"Güvenlik stoğu eşiğine {result.safety_date:%d.%m.%Y} tarihinde ulaşılması bekleniyor.",
        )
    elif result.level in {"late", "watch"}:
        items["reorder"] = (
            "warning",
            "Satın alma ihtiyacını ve açık siparişleri inceleyin.",
            f"Yeniden sipariş tarihi {result.reorder_date:%d.%m.%Y}. Nokta, termin tüketimiyle güvenlik stoğunun toplamıdır.",
        )
    if result.overdue_arrivals:
        items["late_inbound"] = (
            "warning",
            "Geciken açık siparişlerin teslim tarihlerini teyit edin.",
            f"{result.overdue_arrivals} girişin tarihi geçti veya siparişteki termin aşıldı.",
        )
    return {
        kind: {
            "source": source,
            "level": level,
            "action": action,
            "reason": reason
            + (
                " Tüketim tahmininin güven düzeyi düşük."
                if result.confidence == "low"
                else ""
            ),
            "forecast": {
                "asOf": result.as_of.isoformat(),
                "method": result.method,
                "confidence": result.confidence,
                "outDate": result.out_date.isoformat() if result.out_date else None,
                "safetyDate": result.safety_date.isoformat()
                if result.safety_date
                else None,
                "reorderPoint": str(result.reorder_point)
                if result.reorder_point is not None
                else None,
                "suggestedQuantity": str(result.suggested)
                if result.suggested is not None
                else None,
            },
        }
        for kind, (level, action, reason) in items.items()
    }


def store_forecasts(conn, organization_id, data, affected, at):
    scores = records_for(conn, tbl.stock_forecasts, organization_id)
    affected |= {
        key for key, current in scores.items() if current["model_version"] != VERSION
    }
    if not affected:
        return
    recommendations = records_for(conn, tbl.recommendations, organization_id)
    movements = partition(data["stock_movements"].values())
    orders = partition(data["open_purchase_orders"].values())
    arrivals = partition(data["expected_arrivals"].values())
    needs = partition(data["production_requirements"].values())
    provenance = defaultdict(set)
    for table, _ in RECORDS:
        for row in rows_for(conn, table, organization_id):
            provenance[row.get("material_id", row["id"])].add(row["source"])

    for key in sorted(affected & data["inventory"].keys()):
        material, stock = data["materials"][key], data["inventory"][key]
        result = forecast(
            material, stock, movements[key], orders[key], arrivals[key], needs[key]
        )
        result.sources = sorted(provenance[key])
        payload = result.model_dump(mode="json")
        previous = scores.get(key)
        if (
            previous is None
            or previous["result"] != payload
            or previous["model_version"] != VERSION
        ):
            write = pg_insert(tbl.stock_forecasts).values(
                organization_id=organization_id,
                id=key,
                as_of=stock.as_of,
                model_version=VERSION,
                result=payload,
                computed_at=at,
            )
            conn.execute(
                write.on_conflict_do_update(
                    index_elements=["organization_id", "id"],
                    set_={
                        column: write.excluded[column]
                        for column in (
                            "as_of",
                            "model_version",
                            "result",
                            "computed_at",
                        )
                    },
                )
            )
        source = " + ".join(result.sources)
        active = recommended_actions(result, source)
        for kind, evidence in active.items():
            rec_id = f"{key}:{kind}"
            old = recommendations.get(rec_id)
            if old and old["active"] and old["evidence"] == evidence:
                continue
            rec = pg_insert(tbl.recommendations).values(
                organization_id=organization_id,
                id=rec_id,
                material_id=key,
                kind=kind,
                evidence=evidence,
                active=True,
                created_at=old["created_at"] if old and old["active"] else at,
                updated_at=at,
            )
            conn.execute(
                rec.on_conflict_do_update(
                    index_elements=["organization_id", "id"],
                    set_={
                        column: rec.excluded[column]
                        for column in ("evidence", "active", "created_at", "updated_at")
                    },
                )
            )
        for old in recommendations.values():
            if (
                old["material_id"] == key
                and old["active"]
                and old["kind"] not in active
            ):
                conn.execute(
                    update(tbl.recommendations)
                    .where(
                        tbl.recommendations.c.organization_id == organization_id,
                        tbl.recommendations.c.id == old["id"],
                    )
                    .values(active=False, updated_at=at)
                )


def persist_batch(
    conn: Connection, org, batch: ERPBatch, source: str
) -> dict[str, int]:
    at = now()
    organization_id = org["id"]
    data, writes, affected = merge(conn, org, batch, source, at)
    validate(conn, org, data)
    for table, _ in RECORDS:
        values = writes[table.name]
        if values:
            if table in (tbl.stock_movements, tbl.purchase_records):
                conn.execute(insert(table), values)
                continue
            statement = pg_insert(table)
            columns = {
                column.name: statement.excluded[column.name]
                for column in table.columns
                if not column.primary_key
            }
            conn.execute(
                statement.on_conflict_do_update(
                    index_elements=["organization_id", "id"], set_=columns
                ),
                values,
            )
    store_forecasts(conn, organization_id, data, affected, at)
    return {name: len(records) for name, records in writes.items()}

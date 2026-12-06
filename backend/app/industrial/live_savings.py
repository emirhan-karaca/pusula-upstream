"""Compare same-material, actual purchases from the operator's own ledger."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import text

from app.industrial.erp_contract import Input, Key, Money


class Confirmation(Input):
    baseline: Key
    purchase: Key
    freight: Money
    confirmed: Literal[True]


def rows(conn, org):
    return [dict(row) for row in conn.execute(text("""
        SELECT id,baseline_id,old_cost,actual_cost,old_cost-actual_cost AS difference,approved_at
        FROM industrial.purchase_savings WHERE organization_id=:o ORDER BY approved_at DESC
        """), {"o": org}).mappings()]


def routes(session, origin):
    router = APIRouter(prefix="/purchase-savings")

    @router.get("")
    def listing(request: Request):
        with session(request) as (conn, actor):
            return rows(conn, actor.organization_id)

    @router.post("")
    def confirm(request: Request, form: Confirmation):
        origin(request)
        with session(request, write=True) as (conn, actor):
            org = actor.organization_id
            samples = {record["id"]: record for record in conn.execute(text("""
                SELECT id,material_id,supplier_id,date,unit_price,quantity,total,currency
                FROM industrial.purchase_records WHERE organization_id=:o AND id=ANY(:ids)
                """), {"o": org, "ids": [form.baseline, form.purchase]}).mappings()}
            old, new = samples.get(form.baseline), samples.get(form.purchase)
            if not old or not new:
                raise HTTPException(404, "Alım kaydı bulunamadı.")
            if (old["material_id"] != new["material_id"] or old["supplier_id"] == new["supplier_id"]
                or old["currency"] != new["currency"] or old["date"] >= new["date"]):
                raise HTTPException(422, "Aynı malzemenin daha eski ve farklı tedarikçiye ait kaydını seçin.")
            baseline = (new["quantity"] * old["unit_price"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            actual = new["total"] + form.freight
            if max(baseline, actual) >= Decimal("1e14"):
                raise HTTPException(422, "Tutar çalışma alanı sınırlarını aşıyor.")
            args = {"o": org, "id": form.purchase, "baseline": form.baseline, "freight": form.freight,
                    "old": baseline, "new": actual, "actor": actor.user_id}
            created = conn.scalar(text("""
                INSERT INTO industrial.purchase_savings
                   (organization_id,id,baseline_id,old_cost,actual_cost,freight,approved_by,approved_at)
                VALUES(:o,:id,:baseline,:old,:new,:freight,:actor,now())
                ON CONFLICT DO NOTHING RETURNING id
                """), args)
            if created is None and not conn.scalar(text("""
                SELECT EXISTS(SELECT FROM industrial.purchase_savings
                    WHERE organization_id=:o AND id=:id AND baseline_id=:baseline AND freight=:freight)
                """), args):
                raise HTTPException(409, "Bu alım için başka bir karşılaştırma onaylanmış.")
            return rows(conn, org)

    return router

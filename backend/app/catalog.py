from datetime import datetime
from hashlib import sha256
from pathlib import Path

from app.config import BackendMode
from app.db import Database
from app.domain.documents import standard_scale
from app.domain.pricing import compare_offers, decimal, market_deviation, money, normalized_price
from app.schemas.domain import (
    ActivityEvent,
    AuditRecord,
    InvoiceRecord,
    MonthlySpend,
    Offer,
    Opportunity,
    OpportunityDetail,
    OverviewData,
    PrivacyData,
    Product,
    ProductMonth,
    SaveOfferRequest,
    Schema,
    SourceLayer,
    Supplier,
)

DEMO_MONTHS = ("Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas")


class DemoSeed(Schema):
    monthlySpend: list[MonthlySpend]
    products: list[Product]
    opportunities: list[Opportunity]
    suppliers: dict[str, list[Supplier]]
    offers: list[Offer]
    initialActivity: list[ActivityEvent]
    invoiceRecord: InvoiceRecord
    sourceLayers: list[SourceLayer]
    auditRecords: list[AuditRecord]

    @classmethod
    def load(cls) -> "DemoSeed":
        return cls.model_validate_json((Path(__file__).parent / "data" / "demo.json").read_bytes())


def normalize_name(name: str) -> str:
    return name.translate(str.maketrans("Iİ", "ıi")).casefold()


class Catalog:
    def __init__(self, seed: DemoSeed, database: Database, *, mode: BackendMode, workspace: str | None = None) -> None:
        self.seed = seed
        self.database = database
        self.mode = mode
        self.demo = mode == "demo"
        self.workspace = "demo" if self.demo else workspace

    def for_workspace(self, workspace: str | None) -> "Catalog":
        return Catalog(self.seed, self.database, mode=self.mode, workspace=workspace)

    def _dated_invoices(self):
        return sorted(
            (draft for draft in self.database.confirmed_invoices(self.workspace) if draft.invoice.date),
            key=lambda draft: (datetime.strptime(draft.invoice.date, "%d.%m.%Y"), draft.invoice.id),
        )

    def _live_products(self) -> list[Product]:
        histories = {}
        for draft in self._dated_invoices():
            invoice = draft.invoice
            month = datetime.strptime(invoice.date, "%d.%m.%Y").strftime("%m.%Y")
            for line in invoice.lines:
                if line.unit is None or line.name is None or line.quantity is None or line.total is None:
                    continue
                scale = draft.scales.get(line.id)
                if scale is None or scale.purchaseUnit != line.unit:
                    scale = standard_scale(line.unit)
                key = (normalize_name(line.name), scale.normalizedUnit)
                entry = histories.setdefault(key, {"name": line.name, "supplier": "", "months": {}})
                entry["supplier"] = invoice.supplier or entry["supplier"]
                quantity, total = entry["months"].get(month, (decimal(0), decimal(0)))
                entry["months"][month] = (
                    quantity + decimal(line.quantity) * decimal(scale.unitsPerPackage),
                    total + decimal(line.total),
                )
        products = []
        for (key, unit), item in histories.items():
            points = []
            for month, (quantity, total) in item["months"].items():
                price = money(total / quantity)
                if price > 0:
                    points.append(ProductMonth(month=month, price=float(price)))
            if not points:
                continue
            quantity = item["months"][points[-1].month][0]
            stable_id = sha256(f"{key}:{unit}".encode("utf-8")).hexdigest()[:24]
            products.append(Product(
                id=f"product-{stable_id}", name=item["name"], shortName=item["name"], specification=unit,
                unit=unit, unitLabel=f"TL/{unit}", monthlyQuantity=float(quantity),
                supplier=item["supplier"] or "Belirtilmedi", status="no-index", statusLabel="Endeks yok", history=points,
            ))
        return products

    def products(self) -> list[Product]:
        if not self.demo:
            return self._live_products()
        products = [seeded.model_copy(deep=True) for seeded in self.seed.products]
        # The opening balances and history cover June–November 2026.
        for draft in self._dated_invoices():
            date = datetime.strptime(draft.invoice.date, "%d.%m.%Y")
            if date.year != 2026 or not 6 <= date.month <= 11:
                continue
            month = DEMO_MONTHS[date.month - 6]
            for line in draft.invoice.lines:
                scale = draft.scales[line.id]
                for product in products:
                    name = normalize_name(product.name)
                    if line.name is None or line.unitPrice is None or scale.normalizedUnit != product.unit or not (
                        normalize_name(line.name) + " "
                    ).startswith(name + " "):
                        continue
                    price = normalized_price(line.unitPrice, scale.unitsPerPackage)
                    if price <= 0:
                        continue
                    for point in product.history:
                        if point.month == month:
                            point.price = float(price)
                            if point is product.history[-1] and draft.invoice.supplier:
                                product.supplier = draft.invoice.supplier
        for product in products:
            delta = market_deviation(product.history[0], product.history[-1], product.monthlyQuantity)
            if delta:
                product.referencePrice = float(delta.expected_price)
                if product.status == "signal":
                    product.monthlyDeviation = float(max(0, delta.monthly_amount))
        return products

    def opportunities(self, products: list[Product] | None = None) -> list[Opportunity]:
        if not self.demo:
            return []
        product_by_id = {product.id: product for product in (products or self.products())}
        result = []
        for original in self.seed.opportunities:
            product = product_by_id[original.productId]
            current = product.history[-1]
            delta = market_deviation(product.history[0], current, product.monthlyQuantity)
            if delta and delta.percent > 0:
                result.append(original.model_copy(update={
                    "currentPrice": current.price,
                    "expectedPrice": float(delta.expected_price),
                    "deviationPercent": float(delta.percent),
                    "deviationAmount": float(delta.monthly_amount),
                }))
        return result

    def opportunity(
        self, opportunity_id: str, products: list[Product] | None = None
    ) -> OpportunityDetail | None:
        products = self.products() if products is None else products
        opportunity = next(
            (item for item in self.opportunities(products) if item.id == opportunity_id), None
        )
        if not opportunity:
            return None
        product = next(item for item in products if item.id == opportunity.productId)
        if opportunity_id == "sut":
            current, manual, _ = self.seed.offers
            offers = [
                current.model_copy(update={"unitPrice": opportunity.currentPrice, "supplier": product.supplier}),
                manual,
            ]
        else:
            offers = [
                Offer(
                    id="current",
                    tag="Mevcut",
                    supplier=product.supplier,
                    source="Faturalarınızdan",
                    unitPrice=opportunity.currentPrice,
                    minimumOrder=0,
                    shipping=0,
                    payment="Kayıtlı değil",
                    isCurrent=True,
                )
            ]
        offers += self.database.offers(opportunity.id)
        comparison = compare_offers(product.monthlyQuantity, offers)
        return OpportunityDetail(
            opportunity=opportunity,
            suppliers=self.seed.suppliers.get(opportunity_id, []),
            offers=[
                offer.model_copy(update={"isRecommended": True})
                if offer.id == comparison.recommendedOfferId
                else offer
                for offer in offers
            ],
            unit=product.unit,
            comparison=comparison,
        )

    def save_offer(self, detail: OpportunityDetail, payload: SaveOfferRequest) -> None:
        if payload.id in {"current", "offer-b"}:
            raise ValueError("Mevcut kayıt yeni bir sesli teklifle değiştirilemez.")
        offer = Offer(
            id=payload.id,
            tag="Teklif C" if payload.id == "offer-c" else "Sesli teklif",
            source="Sizin girişiniz · sesli",
            **payload.offer.model_dump(),
        )
        self.database.save_offer(detail.opportunity.id, offer)

    def overview(self) -> OverviewData:
        products = self.products()
        opportunities = self.opportunities(products)
        milk = self.opportunity("sut", products)
        audit = self.database.audit_log(self.workspace)
        activity = [
            ActivityEvent(
                id=item.id,
                actor="Firewall",
                message=item.action,
                time=item.time,
                status="blocked" if item.result == "blocked" else "success",
            )
            for item in audit
        ]
        invoices = self.database.confirmed_invoices(self.workspace)
        if not self.demo:
            monthly_spend = {}
            for draft in self._dated_invoices():
                month = datetime.strptime(draft.invoice.date, "%d.%m.%Y").strftime("%m.%Y")
                monthly_spend[month] = monthly_spend.get(month, 0) + (draft.invoice.computedSubtotal or 0)
            return OverviewData(
                mode=self.mode, invoiceCount=len(invoices),
                monthlySpend=[MonthlySpend(month=month, value=value) for month, value in monthly_spend.items()],
                products=products, opportunities=[], activity=activity, realizedSaving=0, referenceOverspend=0,
            )
        return OverviewData(
            monthlySpend=self.seed.monthlySpend,
            products=products,
            opportunities=opportunities,
            activity=[*activity, *self.seed.initialActivity][:18],
            potentialSavingMonthly=milk.comparison.potentialSavingMonthly if milk else None,
            potentialSavingYearly=milk.comparison.potentialSavingYearly if milk else None,
            realizedSaving=sum(product.realizedSaving or 0 for product in products),
            referenceOverspend=float(sum(decimal(item.deviationAmount) for item in opportunities)),
            invoiceCount=len(invoices),
        )

    def privacy(self) -> PrivacyData:
        if self.demo:
            return PrivacyData(layers=self.seed.sourceLayers, audit=[
                *self.database.audit_log(self.workspace), *self.seed.auditRecords,
            ])
        return PrivacyData(
            layers=[
                layer if layer.id == "private" else layer.model_copy(update={"state": "closed"})
                for layer in self.seed.sourceLayers
            ],
            audit=self.database.audit_log(self.workspace),
        )

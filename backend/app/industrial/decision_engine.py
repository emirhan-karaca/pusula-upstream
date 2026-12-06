"""Server-side procurement eligibility and explainable weighted ranking."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, Field

Profile = Literal["cost", "urgent", "cash"]
WEIGHTS: dict[Profile, dict[str, int]] = {
    "cost": {
        "price": 65,
        "delivery": 10,
        "quality": 10,
        "reliability": 10,
        "payment": 5,
    },
    "urgent": {
        "price": 10,
        "delivery": 40,
        "quality": 20,
        "reliability": 25,
        "payment": 5,
    },
    "cash": {
        "price": 20,
        "delivery": 10,
        "quality": 10,
        "reliability": 10,
        "payment": 50,
    },
}
CENT = Decimal("0.01")
HUNDRED = Decimal(100)
MAX_QUOTE_FIELD = Decimal(99_999_999)
PAYMENT_TARGET_DAYS = Decimal(90)
REVIEWABLE = {
    "model_review",
    "critical_info_missing",
    "technical_uncertainty",
    "financial_conflict",
    "currency_review",
    "message_budget",
    "task_budget",
}


class TermsEvidence(BaseModel):
    value: str | None
    status: Literal["unknown", "reported", "verified", "conflicting", "human_reviewed"]
    message_id: str
    source_type: Literal["message", "image", "audio"] = "message"


class History(BaseModel):
    id: str
    source: str
    period_start: date
    period_end: date
    orders: int
    defect_percent: Decimal | None
    on_time_percent: Decimal | None


class Amounts(BaseModel):
    quantity: Decimal
    unit_price: Decimal
    list_subtotal: Decimal
    discount: Decimal
    subtotal: Decimal
    freight: Decimal
    taxable: Decimal
    vat_rate: Decimal
    tax: Decimal
    total: Decimal


class Requirements(BaseModel):
    technical: bool | None = None
    stock: bool | None = None
    commercial: bool | None = None
    delivery: bool | None = None
    certificate: bool | None = None


class Offer(BaseModel):
    id: str
    supplier_id: str
    supplier: str
    source_message: str | None
    version: int
    status: Literal["eligible", "review", "excluded"] = "review"
    technical_status: str | None = None
    certificate: bool | None = None
    catalog_as_of: date | None = None
    catalog_source: str | None = None
    history: History | None = None
    review_allowed: bool = False
    review_id: str | None = None
    review_reason: str | None = None
    fields: dict[str, TermsEvidence] = Field(default_factory=dict)
    excluded: list[str] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list)
    amounts: Amounts | None = None
    lead_days: int | None = None
    payment_days: Decimal | None = None
    deposit_percent: Decimal | None = None
    factors: dict[str, Decimal | None] = Field(default_factory=dict)
    contributions: dict[str, Decimal] = Field(default_factory=dict)
    requirements: Requirements = Field(default_factory=Requirements)
    score_lower: Decimal | None = None
    score_upper: Decimal | None = None

    def value(self, key: str) -> str | None:
        evidence = self.fields.get(key)
        return (
            evidence.value
            if evidence and evidence.status not in {"unknown", "conflicting"}
            else None
        )


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def number(value: str | None, *, maximum: Decimal = MAX_QUOTE_FIELD) -> Decimal | None:
    if not value:
        return None
    try:
        result = Decimal(value)
        return result if result.is_finite() and 0 <= result <= maximum else None
    except InvalidOperation:
        return None


def day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def evaluate(
    offer: Offer,
    *,
    quantity: Decimal,
    deadline: date,
    today: date,
    sku: str,
    certificate_required: bool,
    handoff: str | None,
) -> Offer:
    value = offer.value
    excluded, unresolved = offer.excluded, offer.unresolved
    if handoff and handoff not in REVIEWABLE:
        if handoff in {
            "not_available",
            "insufficient_stock",
            "partial_delivery",
            "late_delivery",
            "technical_mismatch",
            "lot_size",
        }:
            excluded.append(handoff)
        else:
            unresolved.append("restricted_review")
    if offer.source_message is None:
        unresolved.append("source_missing")
    if (
        offer.technical_status == "incompatible"
        or (value("code") and value("code") != sku)
        or value("technical") == "different"
    ):
        excluded.append("technical_mismatch")
    elif (
        value("technical") != "conforming"
        or not value("code")
        or (
            offer.technical_status != "compatible"
            and offer.fields["technical"].status != "human_reviewed"
        )
    ):
        unresolved.append("technical")
    if certificate_required:
        if offer.certificate is False:
            excluded.append("certificate_missing")
        elif offer.certificate is None:
            unresolved.append("certificate")
    numerics = {
        key: number(value(key), maximum=maximum)
        for key, maximum in (
            ("stock", MAX_QUOTE_FIELD),
            ("offered", MAX_QUOTE_FIELD),
            ("minimum", MAX_QUOTE_FIELD),
            ("pack", MAX_QUOTE_FIELD),
            ("unitPrice", MAX_QUOTE_FIELD),
            ("freight", MAX_QUOTE_FIELD),
            ("discountPct", HUNDRED),
            ("vatPct", HUNDRED),
            ("depositPct", HUNDRED),
            ("paymentDays", Decimal(730)),
        )
    }
    for field, amount in numerics.items():
        if amount is None:
            unresolved.append(field)
    for field in ("unitPrice", "freight"):
        value_as_number = numerics[field]
        if value_as_number is not None and value_as_number != money(value_as_number):
            numerics[field] = None
            unresolved.append(field)
    stock, offered, minimum, pack = (
        numerics[k] for k in ("stock", "offered", "minimum", "pack")
    )
    if (stock is not None and stock < quantity) or (
        offered is not None and offered < quantity
    ):
        excluded.append("insufficient_stock")
    if value("partial") == "two lots":
        excluded.append("partial_delivery")
    if (minimum is not None and quantity < minimum) or (
        pack is not None and (not pack or quantity % pack)
    ):
        excluded.append("lot_size")
    delivery = day(value("delivery"))
    if delivery is None:
        unresolved.append("delivery")
    elif delivery < today or delivery > deadline:
        excluded.append("late_delivery" if delivery > deadline else "delivery_in_past")
    else:
        offer.lead_days = (delivery - today).days
    until = day(value("validUntil"))
    if until is None:
        unresolved.append("validUntil")
    elif until < today:
        excluded.append("expired")
    if value("currency") != "TRY":
        unresolved.append("currency")
    price, discount, freight, vat = (
        numerics[k] for k in ("unitPrice", "discountPct", "freight", "vatPct")
    )
    if (
        price is not None
        and discount is not None
        and freight is not None
        and vat is not None
        and value("currency") == "TRY"
    ):
        list_subtotal = money(quantity * price)
        net = money(quantity * price * (1 - discount / HUNDRED))
        taxable = net + money(freight)
        tax = money(taxable * vat / HUNDRED)
        offer.amounts = Amounts(
            quantity=quantity,
            unit_price=money(price),
            list_subtotal=list_subtotal,
            discount=list_subtotal - net,
            subtotal=net,
            freight=money(freight),
            taxable=taxable,
            vat_rate=vat,
            tax=tax,
            total=taxable + tax,
        )
        if max(list_subtotal, offer.amounts.total) > Decimal("99999999999999.99"):
            unresolved.append("financial_range")
        declared = number(value("declaredNet"), maximum=Decimal(99999999999999))
        declared_total = number(value("declaredTotal"), maximum=Decimal(99999999999999))
        if (declared is not None and declared != net) or (
            declared_total is not None and declared_total != offer.amounts.total
        ):
            unresolved.append("financial_conflict")
    if handoff in REVIEWABLE and not offer.review_id:
        unresolved.append("human_confirmation")
    offer.payment_days = numerics["paymentDays"]
    offer.deposit_percent = numerics["depositPct"]
    offer.excluded = list(dict.fromkeys(excluded))
    offer.unresolved = list(dict.fromkeys(unresolved))
    unavailable = {
        "insufficient_stock",
        "partial_delivery",
        "lot_size",
        "not_available",
    }
    commercial_fields = {
        "unitPrice",
        "freight",
        "discountPct",
        "vatPct",
        "depositPct",
        "paymentDays",
        "currency",
        "validUntil",
        "expired",
        "financial_conflict",
        "financial_range",
        "unit",
        "priceUnit",
    }
    offer.requirements = Requirements(
        technical=False
        if "technical_mismatch" in excluded
        else None
        if "technical" in unresolved
        else True,
        stock=False
        if unavailable.intersection(excluded)
        else True
        if all(value is not None for value in (stock, offered, minimum, pack))
        else None,
        delivery=False
        if {"late_delivery", "delivery_in_past"}.intersection(excluded)
        else True
        if offer.lead_days is not None
        else None,
        commercial=True
        if offer.amounts and not commercial_fields.intersection(excluded + unresolved)
        else None,
        certificate=offer.certificate if certificate_required else True,
    )
    offer.status = "excluded" if excluded else "review" if unresolved else "eligible"
    return offer


def rank(offers: list[Offer], profile: Profile) -> list[Offer]:
    eligible = [
        offer for offer in offers if offer.status == "eligible" and offer.amounts
    ]
    cheapest = min(
        (offer.amounts.total for offer in eligible if offer.amounts), default=Decimal(0)
    )
    fastest = min(
        (offer.lead_days for offer in eligible if offer.lead_days is not None),
        default=0,
    )
    weights = WEIGHTS[profile]
    for offer in eligible:
        if offer.amounts is None or offer.lead_days is None:
            continue
        history = offer.history
        offered_price = offer.amounts.total
        offer.factors = {
            "price": HUNDRED
            if not offered_price
            else cheapest * HUNDRED / offered_price,
            "delivery": Decimal(fastest + 1) * HUNDRED / (offer.lead_days + 1),
            "quality": HUNDRED - history.defect_percent
            if history and history.defect_percent is not None
            else None,
            "reliability": history.on_time_percent if history else None,
            "payment": (
                min(offer.payment_days, PAYMENT_TARGET_DAYS)
                * (HUNDRED - offer.deposit_percent)
                / PAYMENT_TARGET_DAYS
                if offer.payment_days is not None and offer.deposit_percent is not None
                else None
            ),
        }
        contributions = {
            key: score * weights[key] / HUNDRED
            for key, score in offer.factors.items()
            if score is not None
        }
        lower = sum(contributions.values(), Decimal(0))
        upper = lower + sum(
            weights[k] for k, score in offer.factors.items() if score is None
        )
        offer.factors = {
            key: money(score) if score is not None else None
            for key, score in offer.factors.items()
        }
        offer.contributions = {
            key: money(value) for key, value in contributions.items()
        }
        offer.score_lower, offer.score_upper = money(lower), money(upper)
    eligible.sort(
        key=lambda offer: (
            -(offer.score_lower or 0),
            -(offer.score_upper or 0),
            offer.supplier_id,
        )
    )
    return eligible

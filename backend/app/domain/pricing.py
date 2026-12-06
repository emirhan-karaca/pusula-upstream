from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.schemas.domain import Offer, OfferComparison, OfferTotal, ProductMonth

MONEY = Decimal("0.01")
PERCENT = Decimal("0.1")


def decimal(value: float | int | Decimal) -> Decimal:
    return Decimal(str(value))


def money(value: Decimal) -> Decimal:
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)


def tr_number(value: float | int | Decimal, digits: int = 2) -> str:
    rounded = decimal(value).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return format(rounded, f",.{digits}f").translate(str.maketrans(".,", ",."))


@dataclass(frozen=True)
class MarketDeviation:
    expected_price: Decimal
    percent: Decimal
    monthly_amount: Decimal


def market_deviation(
    base: ProductMonth, current: ProductMonth, monthly_quantity: float
) -> MarketDeviation | None:
    if base.index is None or current.index is None:
        return None
    expected = money(decimal(base.price) * decimal(current.index) / decimal(base.index))
    if expected == 0:
        return None
    difference = decimal(current.price) - expected
    percent = (difference / expected * 100).quantize(PERCENT, rounding=ROUND_HALF_UP)
    return MarketDeviation(expected, percent, money(difference * decimal(monthly_quantity)))


def monthly_total(monthly_quantity: float, offer: Offer) -> Decimal:
    order_size = max(decimal(monthly_quantity), decimal(offer.minimumOrder))
    return money(order_size * decimal(offer.unitPrice) + decimal(offer.shipping))


def compare_offers(monthly_quantity: float, offers: list[Offer]) -> OfferComparison:
    rows = [
        OfferTotal(
            offerId=offer.id,
            monthlyTotal=float(monthly_total(monthly_quantity, offer)),
            comparable=offer.minimumOrder <= monthly_quantity,
        )
        for offer in offers
    ]
    current = next((row for row, offer in zip(rows, offers) if offer.isCurrent), None)
    eligible = [
        row
        for row, offer in zip(rows, offers)
        if not offer.isCurrent and row.comparable
    ]
    best = min(eligible, key=lambda row: (row.monthlyTotal, row.offerId), default=None)
    comparison = OfferComparison(monthlyQuantity=monthly_quantity, totals=rows)
    if current and best and best.monthlyTotal < current.monthlyTotal:
        monthly = money(decimal(current.monthlyTotal) - decimal(best.monthlyTotal))
        comparison.recommendedOfferId = best.offerId
        comparison.potentialSavingMonthly = float(monthly)
        comparison.potentialSavingYearly = float(monthly * 12)
    return comparison


def normalized_price(unit_price: float, units_per_package: float) -> Decimal:
    return money(decimal(unit_price) / decimal(units_per_package))

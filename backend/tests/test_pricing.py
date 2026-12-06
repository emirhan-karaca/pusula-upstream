from decimal import Decimal

from app.catalog import DemoSeed
from app.domain.pricing import compare_offers, market_deviation, normalized_price


def test_jury_pricing_matches_frontend_demo():
    seed = DemoSeed.load()
    milk = next(product for product in seed.products if product.id == "sut")
    expected = next(opportunity for opportunity in seed.opportunities if opportunity.id == "sut")
    signal = market_deviation(milk.history[0], milk.history[-1], milk.monthlyQuantity)

    assert signal is not None
    assert signal.expected_price == Decimal("13.39")
    assert signal.percent == Decimal("12.0") == Decimal(str(expected.deviationPercent))
    assert signal.monthly_amount == Decimal("805.00") == Decimal(str(expected.deviationAmount))
    assert normalized_price(180, 12) == Decimal("15.00")

    comparison = compare_offers(milk.monthlyQuantity, seed.offers)
    totals = {row.offerId: row for row in comparison.totals}
    assert totals["current"].monthlyTotal == 7500
    assert totals["offer-b"].monthlyTotal == 10500
    assert totals["offer-b"].comparable is False
    assert totals["offer-c"].monthlyTotal == 5500
    assert comparison.recommendedOfferId == "offer-c"
    assert comparison.potentialSavingMonthly == 2000
    assert comparison.potentialSavingYearly == 24000

import type { Offer, OfferComparison, ProductMonth } from "@/types/domain";

function roundTo(value: number, digits: number) {
  const scale = 10 ** digits;
  const absolute = Math.abs(value) * scale;
  const rounded = Math.round(absolute + Number.EPSILON * Math.max(absolute, 1));
  return (Math.sign(value) * rounded) / scale;
}

export function marketDeviation(base: ProductMonth, current: ProductMonth, monthlyQuantity: number) {
  if (!base.index || !current.index) return undefined;
  const expectedPrice = roundTo((base.price * current.index) / base.index, 2);
  if (expectedPrice === 0) return undefined;
  const difference = current.price - expectedPrice;
  return {
    expectedPrice,
    deviationPercent: roundTo((difference / expectedPrice) * 100, 1),
    deviationAmount: roundTo(difference * monthlyQuantity, 2),
  };
}

export function compareOffers(monthlyQuantity: number, offers: Offer[]): OfferComparison {
  const totals = offers.map((offer) => ({
    offerId: offer.id,
    monthlyTotal: roundTo(
      Math.max(monthlyQuantity, offer.minimumOrder) * offer.unitPrice + offer.shipping,
      2,
    ),
    comparable: offer.minimumOrder <= monthlyQuantity,
  }));
  const currentId = offers.find((offer) => offer.isCurrent)?.id;
  const current = totals.find((total) => total.offerId === currentId);
  const recommended = totals
    .filter((total) => total.comparable && total.offerId !== currentId)
    .sort((a, b) => a.monthlyTotal - b.monthlyTotal || (a.offerId > b.offerId ? 1 : -1))[0];
  if (!current || !recommended || recommended.monthlyTotal >= current.monthlyTotal) {
    return { monthlyQuantity, totals };
  }
  const monthly = roundTo(current.monthlyTotal - recommended.monthlyTotal, 2);
  return {
    monthlyQuantity,
    totals,
    recommendedOfferId: recommended.offerId,
    potentialSavingMonthly: monthly,
    potentialSavingYearly: roundTo(monthly * 12, 2),
  };
}

export function calculateProductChange(history: { price: number }[]) {
  if (history.length < 2) return 0;
  return (history.at(-1)!.price / history[0].price - 1) * 100;
}

export function calculateMonthlyCost(product: {
  monthlyQuantity: number;
  history: { price: number }[];
}) {
  return roundTo(product.monthlyQuantity * (product.history.at(-1)?.price ?? 0), 2);
}

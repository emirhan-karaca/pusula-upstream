const currencyFormatter = new Intl.NumberFormat("tr-TR", {
  maximumFractionDigits: 0,
});

const decimalFormatter = new Intl.NumberFormat("tr-TR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

const compactFormatter = new Intl.NumberFormat("tr-TR", {
  notation: "compact",
  maximumFractionDigits: 1,
});

export function formatCurrency(value: number) {
  return currencyFormatter.format(value) + " TL";
}

export function formatDecimal(value: number) {
  return decimalFormatter.format(value);
}

export function formatCompactCurrency(value: number) {
  return compactFormatter.format(value) + " TL";
}

export function formatPercent(value: number, digits = 1) {
  const sign = value >= 0 ? "+" : "−";
  return sign + "%" + Math.abs(value).toFixed(digits).replace(".", ",");
}

export { calculateMonthlyCost, calculateProductChange } from "@/lib/domain/pricing";

import type { Decision, Material, Profile, Quote, Stock } from "../domain";
import { scenario } from "./scenario";

const dayMs = 86_400_000;
export const daysBetween = (a: string, b: string) => (Date.parse(b) - Date.parse(a)) / dayMs;
export function dateAfter(base: string, days: number, business = false) {
  const value = new Date(base + "T00:00:00Z");
  for (let remaining = Math.ceil(days); remaining > 0;) {
    value.setUTCDate(value.getUTCDate() + 1);
    if (!business || (value.getUTCDay() !== 0 && value.getUTCDay() !== 6)) remaining--;
  }
  return value.toISOString().slice(0, 10);
}
// A constant-rate preview for the synthetic scenario, with dated inbound stock.
export function project(stock: Stock): Material["forecast"] {
  const { asOf, variation, forecastDays, coverTarget } = scenario;
  const { onHand, daily, safety, leadDays } = stock;
  if (daily === null || daily <= 0) throw new Error("Sentetik veri için pozitif tüketim gerekli.");
  const incoming = stock.incoming
    .map((i) => ({ day: daysBetween(asOf, i.date), quantity: i.quantity }))
    .filter((i) => i.day >= 0)
    .sort((a, b) => a.day - b.day);
  function crossing(threshold: number, rate: number) {
    let days = Math.max(0, (onHand - threshold) / rate);
    for (const entry of incoming) {
      if (entry.day > days || days === 0) break;
      days += entry.quantity / rate;
    }
    return days;
  }
  const baseDays = onHand / daily;
  const coverDays = crossing(0, daily);
  const reorderPoint = daily * leadDays + safety;
  // An outstanding order can cover the reorder point before physical depletion.
  const usable = incoming.filter((i) => i.day <= baseDays).reduce((n, i) => n + i.quantity, 0);
  const reorderIn = Math.max(0, (onHand + usable - reorderPoint) / daily);
  const level =
    coverDays < leadDays ? "critical" : reorderIn === 0 ? "late" : reorderIn <= 7 ? "watch" : "ok";
  return {
    baseDays,
    coverDays,
    safetyDays: crossing(safety, daily),
    reorderPoint,
    reorderDate: dateAfter(asOf, Math.floor(reorderIn)),
    outDate: dateAfter(asOf, coverDays),
    suggested: level === "ok" ? 0 : Math.max(0, daily * coverTarget - usable),
    level,
    lowDays: crossing(0, daily * (1 + variation)),
    highDays: crossing(0, daily * (1 - variation)),
    points: Array.from({ length: forecastDays }, (_, day) => {
      const balance = onHand + incoming.filter((i) => i.day <= day).reduce((n, i) => n + i.quantity, 0);
      const at = (rate: number) => Math.max(0, balance - day * rate);
      return {
        date: dateAfter(asOf, day),
        expected: at(daily),
        lower: at(daily * (1 + variation)),
        upper: at(daily * (1 - variation)),
      };
    }),
  };
}
export function previewDecision(
  quotes: Quote[],
  quantity: number,
  deadline: string,
  profile: Profile,
  requestedInfo: string[],
): Decision {
  const eligible = quotes.filter(
    (q) =>
      q.technical &&
      q.certified &&
      q.available >= quantity &&
      q.minimum <= quantity &&
      q.deliveryDate <= deadline,
  );
  const min = Math.min(...eligible.map((q) => q.net));
  const weights = scenario.weights[profile];
  const ranking = eligible
    .map((q) => {
      const scores = [
        Math.max(0, 100 - (q.net / min - 1) * 500),
        Math.max(0, 100 - (daysBetween(scenario.asOf, q.deliveryDate) - 2) * 15),
        q.onTime,
        q.defects === null ? null : Math.max(0, 100 - q.defects * 20),
        Math.min(100, (q.paymentDays / 60) * 100),
      ];
      const contributions = scores.map((s, i) => (s === null ? null : (s * weights[i]) / 100));
      const lower = contributions.reduce<number>((sum, n) => sum + (n ?? 0), 0);
      const upper = contributions.reduce<number>((sum, n, i) => sum + (n === null ? weights[i] : 0), lower);
      return { quoteId: q.id, lower, upper, contributions };
    })
    .sort((a, b) => b.lower - a.lower || a.quoteId.localeCompare(b.quoteId));
  const top = ranking[0];
  const recommendedId =
    top && ranking.slice(1).every((other) => top.lower > other.upper) ? top.quoteId : null;
  return { profile, weights, ranking, recommendedId, requestedInfo };
}

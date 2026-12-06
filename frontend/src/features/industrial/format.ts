export const num = (v: number, digits = 0) =>
  v.toLocaleString("tr-TR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const money = (minor: number, digits = 0) => num(minor / 100, digits) + " TL";
export const qty = (v: number) => v.toLocaleString("tr-TR", { maximumFractionDigits: 3 });
export const monthName = (iso: string) =>
  new Date(iso + "T12:00:00Z").toLocaleDateString("tr-TR", { month: "long", timeZone: "UTC" });
export function monthsIncluded(from: string, to: string) {
  const [startYear, startMonth] = from.split("-").map(Number),
    [endYear, endMonth] = to.split("-").map(Number);
  return (endYear - startYear) * 12 + endMonth - startMonth + 1;
}
export const shortDate = (iso: string, year = false) =>
  new Date(iso.length === 10 ? iso + "T12:00:00Z" : iso).toLocaleDateString("tr-TR", {
    day: "numeric",
    month: "short",
    ...(year ? { year: "numeric" } : {}),
    timeZone: "Europe/Istanbul",
  });
export const time = (iso: string) =>
  new Date(iso).toLocaleTimeString("tr-TR", {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Europe/Istanbul",
  });
export const levels = {
  unknown: "Veri yetersiz",
  critical: "Kritik",
  late: "Sipariş gecikti",
  watch: "Yakında sipariş",
  ok: "Yeterli",
};
export const statuses = {
  pending: "Yanıt bekleniyor",
  short: "Kısa liste",
  weak: "Uygun · puanı düşük",
  deliv: "Elendi · teslimat",
  human: "Kararınız gerekli",
  terms: "Eksik bilgi · takipte",
  tech: "Elendi · teknik",
  stock: "Stok yok",
  noreply: "Yanıt gelmedi · görüşme kapandı",
};
export const priorities = { urgent: "Acil üretim", cost: "Maliyet odaklı", cash: "Nakit akışı" };
export const erpStates = { connected: "Bağlı", disconnected: "Bağlı değil", error: "Bağlantı hatası" };
export const criteria = [
  "Toplam maliyet",
  "Teslim süresi",
  "Teslimat performansı",
  "Kusur oranı",
  "Ödeme vadesi",
];

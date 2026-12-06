import type { Conversation, Workspace } from "./domain";
import { supplierDisplayName } from "./supplier-display";

export function supplier(w: Workspace, id: string) {
  const name = w.suppliers.find((s) => s.id === id)?.name;
  return w.foundation?.dataset === "live" ? name ?? "Tedarikçi bilgisi eksik" : supplierDisplayName(name);
}
export function primaryMaterial(w: Workspace) {
  const material = w.materials.find((m) => m.id === w.rfq.materialId);
  if (!material) throw new Error("Kampanyanın malzeme kaydı eksik.");
  return material;
}
export function answered(c: Conversation) {
  return c.status !== "pending" && c.status !== "noreply";
}
export function funnel(w: Workspace): [string, number][] {
  const contacts = w.rfq.conversations;
  const stock = contacts.filter((c) => answered(c) && c.status !== "stock");
  const tech = stock.filter((c) => c.status !== "tech");
  const terms = tech.filter((c) => c.status !== "terms" && c.status !== "human");
  return [
    ["Tedarikçi keşfi", w.rfq.candidates.length],
    ["İletişim başlatıldı", contacts.length],
    ["Yanıt alındı", contacts.filter(answered).length],
    ["Stok teyit edildi", stock.length],
    ["Teknik uyum", tech.length],
    ["Ticari koşullar tamam", terms.length],
    ["Teslimat şartı uygun", terms.filter((c) => c.status !== "deliv").length],
    ["Kısa liste", contacts.filter((c) => c.status === "short").length],
  ];
}
export function unitChange(previous: number, current: number) {
  return previous > 0 ? ((current - previous) / previous) * 100 : null;
}

import type { Workspace } from "./domain";

// The synthetic recommendation contains only two eligible directory entries.
// No matching peer purchases, peer terms, or ranking signals enter the demo payload.
const demoAlternatives = { sku: "MK-1042", suppliers: ["B", "s6"] } as const;

export function previousPurchase(w: Workspace) {
  const material = w.materials.find((m) => m.id === w.rfq.materialId);
  if (!material) return;
  return w.purchases
    .filter((p) => p.materialId === material.id && p.supplierId === material.incumbentId && p.price > 0)
    .sort((a, b) => b.date.localeCompare(a.date))[0];
}

export function marketOpportunity(w: Workspace) {
  const material = w.materials.find((m) => m.id === w.rfq.materialId);
  if (material?.sku !== demoAlternatives.sku || !previousPurchase(w)) return;
  if (!demoAlternatives.suppliers.every((id) => w.suppliers.some((supplier) => supplier.id === id))) return;
  return { material, suppliers: demoAlternatives.suppliers };
}

export function opportunityWorkspace(w: Workspace) {
  return w.opportunity ? { ...w, ...w.opportunity } : undefined;
}

export function verifiedPurchase(w: Workspace) {
  return w.purchases.find((p) => p.comparison && p.comparison.orderId === w.order?.id);
}

export function purchaseSaving(purchase: NonNullable<ReturnType<typeof verifiedPurchase>>) {
  const baseline = purchase.comparison?.baselineUnitPrice;
  return baseline === undefined ? 0 : Math.round(baseline * purchase.quantity) - purchase.total;
}

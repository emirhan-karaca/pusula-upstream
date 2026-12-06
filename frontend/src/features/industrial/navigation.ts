export const screens = {
  briefing: "Bugün",
  inventory: "Stoklar",
  sourcing: "Tedarik arama",
  recommend: "Muse 5+1 Öneri",
  offers: "Teklif karşılaştır",
  suppliers: "Firma rehberi",
  documents: "Belgeler",
  risk: "Riskler",
  erp: "Veri bağlantıları",
  expert: "Pusula asistan",
} as const;
export type Screen = keyof typeof screens;
export const href = (screen: Screen) => "/industrial/" + screen;
export const opportunityHref = (screen: "sourcing" | "offers" | "documents") =>
  href(screen) + "?flow=opportunity";
export const screenFor = (name: string): Screen =>
  Object.hasOwn(screens, name) ? (name as Screen) : "expert";

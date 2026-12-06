import weightsPayload from "./data/supplier_net_muse_weights.json";
import type { Workspace } from "./domain";

export type MuseMaterial = {
  id: string;
  sku: string;
  name: string;
  category: string;
  unit: string;
  specification: string;
  incumbent_id: string | null;
  lead_days: number;
  minimum_order: number;
  previous_price_tl: number;
  current_price_tl: number;
  on_hand: number;
  reserved: number;
};

export type MuseSupplier = {
  id: string;
  name: string;
  city: string;
  category: string;
  channel: string;
  orders: number;
  on_time_percent: number | null;
  defect_percent: number | null;
};

export type MuseOfferRow = {
  supplier_id: string;
  supplier_name: string;
  supplier_city: string;
  material_id: string;
  material_sku: string;
  material_name: string;
  unit_price_tl: number | null;
  vade_gun: number;
  delivery_days: number;
  stock_qty: number;
  moq_qty: number;
  invoice_updated_at: string | null;
  cooldown_until: string | null;
  source: string;
};

export type MuseRecentQuote = {
  id: string;
  request_id: string;
  supplier_id: string;
  supplier_name: string;
  material_id: string;
  material_sku: string;
  material_name: string;
  slot_type: string;
  probability_pct: number;
  requested_qty: number;
  quoted_unit_price_tl: number | null;
  effective_price_tl: number | null;
  vade_gun: number;
  delivery_days: number;
  in_stock: boolean;
  status: string;
  created_at: string;
};

export type MuseCatalogPayload = {
  company: {
    id: string;
    slug: string;
    name: string;
    location: string;
    dataset: string;
  };
  materials: MuseMaterial[];
  suppliers: MuseSupplier[];
  offers: MuseOfferRow[];
  recent_quotes: MuseRecentQuote[];
  cities: string[];
  stats: {
    material_count: number;
    supplier_count: number;
    total_pairs: number;
    fresh_db_pairs: number;
    db_coverage_pct: number;
  };
  model_metrics: Record<string, number>;
};

export type MuseCandidateItem = {
  supplier_id: string;
  name: string;
  city: string;
  category: string;
  distance_km: number;
  service_radius_km: number;
  vade_gun: number;
  teslimat_suresi_gun: number;
  gecikme_olasiligi: number;
  fire_orani: number;
  moq_birim: number;
  stock_qty: number;
  referrals_7d: number;
  stockout_count: number;
  unit_price_tl: number | null;
  nominal_qty_price_tl: number | null;
  effective_price_tl: number | null;
  invoice_age_days: number | null;
  source: string;
  is_incumbent: boolean;
  probability?: number;
  probability_pct: number;
  saving_pct_vs_current: number | null;
  slot_type?: "db" | "kesif";
};

export type MuseRecommendPayload = {
  material: {
    id: string;
    sku: string;
    name: string;
    category: string;
    unit: string;
    current_price_tl: number;
  };
  ref_effective_price_tl: number;
  db_coverage: {
    fresh_in_range: number;
    exploration_in_range: number;
    cooldown_excluded: string[];
    total_carrying_product: number;
    coverage_pct: number;
  };
  selected_5_plus_1: MuseCandidateItem[];
  all_db_probabilities: MuseCandidateItem[];
};

export type MuseQuoteResult = {
  quote_id: string;
  supplier_id: string;
  name: string;
  city: string;
  slot_type: string;
  probability_pct: number;
  in_stock: boolean;
  available_qty: number;
  quoted_unit_price_tl: number | null;
  list_unit_price_tl?: number | null;
  effective_price_tl: number | null;
  vade_gun: number;
  delivery_days: number;
  saving_tl: number | null;
  saving_pct: number | null;
  status: string;
};

export type MuseCollectPayload = {
  request_id: string;
  ref_effective_price_tl: number;
  quotes: MuseQuoteResult[];
  db_updated: string[];
  cooldown_triggered: string[];
};

export type RecommendInput = {
  material_id: string;
  quantity: number;
  current_effective_price_tl: number;
  segment: "kucuk" | "orta" | "buyuk";
  city: string;
  remaining_budget_tl: number;
  priority_note: string;
  temperature: number;
  seed: number | null;
};

export type SlotQuoteInput = {
  supplier_id: string;
  slot_type: "db" | "kesif";
  probability_pct: number;
  quoted_unit_price_tl?: number | null;
  vade_gun?: number | null;
  delivery_days?: number | null;
  in_stock?: boolean | null;
  available_qty?: number | null;
};

const CITY_TABLE: Array<[string, number, number]> = [
  ["kocaeli", 40.765, 29.94],
  ["gebze", 40.802, 29.431],
  ["bursa", 40.189, 29.061],
  ["nosab", 40.236, 28.943],
  ["istanbul (anadolu)", 40.99, 29.029],
  ["istanbul", 41.015, 28.979],
  ["ankara", 39.933, 32.859],
  ["izmir", 38.423, 27.143],
  ["tekirdag", 40.978, 27.511],
  ["sakarya", 40.773, 30.394],
  ["eskisehir", 39.776, 30.52],
  ["konya", 37.871, 32.484],
];

const DEFAULT_CITIES = [
  "Bursa",
  "Kocaeli",
  "İstanbul (Avrupa)",
  "İstanbul (Anadolu)",
  "Ankara",
  "İzmir",
  "Sakarya",
  "Tekirdağ",
  "Eskişehir",
  "Konya",
];

function foldTr(text: string | null | undefined): string {
  return (text ?? "")
    .replace(/[çÇ]/g, "c")
    .replace(/[ğĞ]/g, "g")
    .replace(/[ıİ]/g, "i")
    .replace(/[öÖ]/g, "o")
    .replace(/[şŞ]/g, "s")
    .replace(/[üÜ]/g, "u")
    .toLowerCase()
    .trim();
}

function cityCoords(rawCity: string | null | undefined): [number, number] {
  const f = foldTr(rawCity);
  for (const [needle, lat, lon] of CITY_TABLE) {
    if (f.includes(needle)) return [lat, lon];
  }
  return [40.189, 29.061];
}

function haversineKm(a: [number, number], b: [number, number]): number {
  const rad = Math.PI / 180;
  const dLat = (b[0] - a[0]) * rad;
  const dLon = (b[1] - a[1]) * rad;
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.sin(dLon / 2) ** 2;
  return Math.round(2 * 6371 * Math.atan2(Math.sqrt(h), Math.sqrt(Math.max(0, 1 - h))) * 100) / 100;
}

function categoryStems(val: string | null | undefined): Set<string> {
  const tokens = new Set<string>();
  for (const part of foldTr(val).replace(/[/·-]/g, " ").split(/\s+/)) {
    const clean = part.replace(/[^a-z0-9]/g, "");
    if (clean.length >= 3) tokens.add(clean.slice(0, 5));
  }
  return tokens;
}

function categoriesMatch(a: string, b: string): boolean {
  const sa = categoryStems(a);
  const sb = categoryStems(b);
  for (const t of sa) if (sb.has(t)) return true;
  return false;
}

function hash32(str: string): number {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v));
}

function volumeDiscountPrice(base: number, qty: number): number {
  if (qty >= 250) return Math.round(base * 0.94 * 10000) / 10000;
  if (qty >= 100) return Math.round(base * 0.97 * 10000) / 10000;
  return Math.round(base * 10000) / 10000;
}

function effectivePrice(
  nominal: number,
  vade: number,
  fire: number,
  delay: number,
): number {
  const dailyFin = Math.pow(1.4, 1 / 365) - 1;
  const vadeB = Math.pow(1 + dailyFin, Math.max(0, vade));
  const fireB = Math.max(0.85, 1 - Math.max(0, fire));
  const delayC = 1 + 0.08 * Math.max(0, delay);
  return Math.round(((nominal / vadeB) / fireB) * delayC * 100) / 100;
}

function erfApprox(x: number): number {
  const sign = x < 0 ? -1 : 1;
  const ax = Math.abs(x);
  const t = 1 / (1 + 0.3275911 * ax);
  const y =
    1 -
    (((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) *
      t) *
      Math.exp(-ax * ax);
  return sign * y;
}

const INV_SQRT2 = 1 / Math.sqrt(2);

function linear(x: number[], w: number[][], b: number[]): number[] {
  return w.map((row, i) => {
    let s = b[i];
    for (let j = 0; j < x.length; j++) s += x[j] * row[j];
    return s;
  });
}

function layernormGelu(x: number[], g: number[], b: number[]): number[] {
  const n = x.length;
  let mean = 0;
  for (let i = 0; i < n; i++) mean += x[i];
  mean /= n;
  let vr = 0;
  for (let i = 0; i < n; i++) vr += (x[i] - mean) * (x[i] - mean);
  const invStd = 1 / Math.sqrt(vr / n + 1e-5);
  return x.map((xi, i) => {
    const h = (xi - mean) * invStd * g[i] + b[i];
    return 0.5 * h * (1 + erfApprox(h * INV_SQRT2));
  });
}

type MockOfferRecord = {
  unit_price_tl: number | null;
  vade_gun: number;
  delivery_days: number;
  stock_qty: number;
  moq_qty: number;
  invoice_updated_at: string | null;
  cooldown_until: string | null;
  stockout_count: number;
  source: string;
};

/** In-memory Demo state synced to Pusula's own Workspace (for `mode === "mock"`). */
export class DemoMuseStore {
  private offers = new Map<string, MockOfferRecord>();
  private recentQuotes: MuseRecentQuote[] = [];
  private initialized = false;

  private key(sid: string, mid: string) {
    return `${sid}::${mid}`;
  }

  private ensureInit(w: Workspace) {
    if (this.initialized) return;
    this.initialized = true;
    const nowMs = Date.now();

    for (const mat of w.materials) {
      const basePrice = mat.currentPrice / 100;
      const pool = this.candidatePool(mat, w);
      for (const sup of pool) {
        const quoteMatch = w.quotes.find((q) => q.materialId === mat.id && q.supplierId === sup.id);
        const purchMatch = w.purchases.find((p) => p.materialId === mat.id && p.supplierId === sup.id);
        const h = hash32(`${mat.id}:${sup.id}`);
        const isInc = sup.id === mat.incumbentId;
        let unitPrice: number | null = null;
        let vade = 30;
        let dlv = Math.max(1, mat.stock.leadDays);
        let stock = 600;
        let source = "kesif_havuzu";
        let invAt: string | null = null;

        if (quoteMatch) {
          unitPrice = Math.round(quoteMatch.price) / 100;
          vade = quoteMatch.paymentDays;
          dlv = quoteMatch.lead;
          stock = quoteMatch.available;
          source = "rfq_quotation";
          invAt = new Date(nowMs - 3 * 86400_000).toISOString();
        } else if (purchMatch) {
          unitPrice = Math.round(purchMatch.price) / 100;
          source = "purchase_record";
          invAt = new Date(purchMatch.date).toISOString();
        } else if (isInc || h % 100 < 55) {
          const variance = isInc ? 1.0 : 0.9 + (h % 20) / 100;
          unitPrice = Math.round(basePrice * variance * 100) / 100;
          vade = isInc ? 45 : [15, 30, 45, 60][(h >> 4) % 4];
          dlv = Math.max(1, mat.stock.leadDays + ((h >> 6) % 5) - 2);
          stock = 350 + ((h >> 8) % 1400);
          source = isInc ? "incumbent_erp" : "erp_invoice";
          invAt = new Date(nowMs - (4 + ((h >> 12) % 30)) * 86400_000).toISOString();
        }

        if (unitPrice !== null) {
          this.offers.set(this.key(sup.id, mat.id), {
            unit_price_tl: unitPrice,
            vade_gun: vade,
            delivery_days: dlv,
            stock_qty: stock,
            moq_qty: 100,
            invoice_updated_at: invAt,
            cooldown_until: null,
            stockout_count: 0,
            source,
          });
        }
      }
    }
  }

  private candidatePool(mat: Workspace["materials"][number], w: Workspace) {
    const primary = w.suppliers.filter(
      (s) =>
        s.id === mat.incumbentId ||
        categoriesMatch(mat.category, s.category) ||
        this.offers.has(this.key(s.id, mat.id)),
    );
    if (primary.length >= 12) return primary;
    const seen = new Set(primary.map((s) => s.id));
    return [...primary, ...w.suppliers.filter((s) => !seen.has(s.id)).slice(0, 12 - primary.length)];
  }

  private referrals7d(sid: string): number {
    const cutoff = Date.now() - 7 * 86400_000;
    return this.recentQuotes.filter(
      (q) => q.supplier_id === sid && new Date(q.created_at).getTime() >= cutoff,
    ).length;
  }

  getCatalog(w: Workspace): MuseCatalogPayload {
    this.ensureInit(w);
    const merged: MuseOfferRow[] = [];
    let totalPairs = 0;
    let freshPairs = 0;

    for (const mat of w.materials) {
      for (const sup of this.candidatePool(mat, w)) {
        totalPairs += 1;
        const rec = this.offers.get(this.key(sup.id, mat.id));
        const hasPrice = rec?.unit_price_tl !== null && rec?.unit_price_tl !== undefined;
        if (hasPrice) freshPairs += 1;
        merged.push({
          supplier_id: sup.id,
          supplier_name: sup.name,
          supplier_city: sup.city,
          material_id: mat.id,
          material_sku: mat.sku,
          material_name: mat.name,
          unit_price_tl: rec?.unit_price_tl ?? null,
          vade_gun: rec?.vade_gun ?? 30,
          delivery_days: rec?.delivery_days ?? Math.max(1, mat.stock.leadDays),
          stock_qty: rec?.stock_qty ?? 600,
          moq_qty: rec?.moq_qty ?? 100,
          invoice_updated_at: rec?.invoice_updated_at ?? null,
          cooldown_until: rec?.cooldown_until ?? null,
          source: rec?.source ?? "kesif_havuzu",
        });
      }
    }

    return {
      company: {
        id: "demo",
        slug: "demo",
        name: w.company.name,
        location: w.company.location,
        dataset: "demo",
      },
      materials: w.materials.map((m) => ({
        id: m.id,
        sku: m.sku,
        name: m.name,
        category: m.category,
        unit: m.unit,
        specification: m.specification ?? "",
        incumbent_id: m.incumbentId,
        lead_days: m.stock.leadDays,
        minimum_order: 100,
        previous_price_tl: m.previousPrice / 100,
        current_price_tl: m.currentPrice / 100,
        on_hand: m.stock.onHand,
        reserved: m.stock.reserved ?? 0,
      })),
      suppliers: w.suppliers.map((s) => ({
        id: s.id,
        name: s.name,
        city: s.city,
        category: s.category,
        channel: s.channel,
        orders: s.history?.orders ?? 0,
        on_time_percent: s.history?.onTime ?? null,
        defect_percent: s.history?.defects ?? null,
      })),
      offers: merged,
      recent_quotes: this.recentQuotes.slice(0, 24),
      cities: Array.from(new Set([w.company.location.split(" ")[0], ...DEFAULT_CITIES])),
      stats: {
        material_count: w.materials.length,
        supplier_count: w.suppliers.length,
        total_pairs: totalPairs,
        fresh_db_pairs: freshPairs,
        db_coverage_pct: Math.round((freshPairs / Math.max(1, totalPairs)) * 1000) / 10,
      },
      model_metrics: weightsPayload.metrics as Record<string, number>,
    };
  }

  recommend(w: Workspace, req: RecommendInput): MuseRecommendPayload {
    this.ensureInit(w);
    const mat = w.materials.find((m) => m.id === req.material_id);
    if (!mat) throw new Error("Malzeme bulunamadı.");

    const reqCoords = cityCoords(req.city);
    const nowMs = Date.now();
    const known: MuseCandidateItem[] = [];
    const exploration: MuseCandidateItem[] = [];
    const cooldownExcluded: string[] = [];

    for (const sup of this.candidatePool(mat, w)) {
      const rec = this.offers.get(this.key(sup.id, mat.id));
      if (rec?.cooldown_until && new Date(rec.cooldown_until).getTime() > nowMs) {
        cooldownExcluded.push(sup.id);
        continue;
      }
      const distKm = haversineKm(reqCoords, cityCoords(sup.city));
      const delayProb = clamp((100 - (sup.history?.onTime ?? 91)) / 100, 0.02, 0.35);
      const fireRate = clamp((sup.history?.defects ?? 1.2) / 100, 0.002, 0.08);
      const vade = rec?.vade_gun ?? 30;
      const dlv = rec?.delivery_days ?? Math.max(1, mat.stock.leadDays);
      const stock = rec?.stock_qty ?? 600;
      const moq = rec?.moq_qty ?? 100;
      const refs = this.referrals7d(sup.id);
      const stockouts = rec?.stockout_count ?? 0;

      if (stock > 0 && stock < req.quantity * 0.25) continue;

      if (rec?.unit_price_tl !== null && rec?.unit_price_tl !== undefined) {
        const nom = volumeDiscountPrice(rec.unit_price_tl, req.quantity);
        const eff = effectivePrice(nom, vade, fireRate, delayProb);
        const ageDays = rec.invoice_updated_at
          ? Math.max(0, Math.round((nowMs - new Date(rec.invoice_updated_at).getTime()) / 86400_000))
          : 5;
        known.push({
          supplier_id: sup.id,
          name: sup.name,
          city: sup.city,
          category: sup.category,
          distance_km: distKm,
          service_radius_km: 700,
          vade_gun: vade,
          teslimat_suresi_gun: dlv,
          gecikme_olasiligi: delayProb,
          fire_orani: fireRate,
          moq_birim: moq,
          stock_qty: stock,
          referrals_7d: refs,
          stockout_count: stockouts,
          unit_price_tl: rec.unit_price_tl,
          nominal_qty_price_tl: nom,
          effective_price_tl: eff,
          invoice_age_days: ageDays,
          source: rec.source,
          is_incumbent: sup.id === mat.incumbentId,
          probability_pct: 0,
          saving_pct_vs_current: null,
        });
      } else {
        exploration.push({
          supplier_id: sup.id,
          name: sup.name,
          city: sup.city,
          category: sup.category,
          distance_km: distKm,
          service_radius_km: 700,
          vade_gun: vade,
          teslimat_suresi_gun: dlv,
          gecikme_olasiligi: delayProb,
          fire_orani: fireRate,
          moq_birim: moq,
          stock_qty: stock,
          referrals_7d: refs,
          stockout_count: stockouts,
          unit_price_tl: null,
          nominal_qty_price_tl: null,
          effective_price_tl: null,
          invoice_age_days: null,
          source: "kesif_bilinmiyor",
          is_incumbent: sup.id === mat.incumbentId,
          probability_pct: 0,
          saving_pct_vs_current: null,
        });
      }
    }

    if (!known.length) {
      throw new Error("Bu malzeme için güncel tedarikçi fiyatı bulunamadı.");
    }

    const efList = known.map((c) => Math.max(1e-6, c.effective_price_tl ?? 1));
    const meanEf = efList.reduce((a, b) => a + b, 0) / efList.length;
    const minEf = Math.min(...efList);
    const refEf =
      req.current_effective_price_tl > 0
        ? req.current_effective_price_tl
        : (mat.currentPrice / 100) * 1.03;
    const maxStok = Math.max(100, ...known.map((c) => c.stock_qty));

    const segK = req.segment === "kucuk" ? 1 : 0;
    const segO = req.segment === "orta" ? 1 : 0;
    const segB = req.segment === "buyuk" ? 1 : 0;
    const estOrder = Math.max(0, req.quantity) * Math.max(0, refEf);
    const butceBaskisi = estOrder > 0 && req.remaining_budget_tl < estOrder * 2 ? 1 : 0;

    const noteL = req.priority_note.toLowerCase();
    const notFiyat = /(ucuz|fiyat|tasarruf|maliyet)/.test(noteL) ? 1 : 0;
    const notVade = /(vade|nakit)/.test(noteL) ? 1 : 0;
    const notHiz = /(acil|hız|hiz)/.test(noteL) ? 1 : 0;
    const notKalite = /(kalite|fire)/.test(noteL) ? 1 : 0;

    const { feat_mean, feat_std, layers } = weightsPayload;
    const logits = known.map((c) => {
      const ef = Math.max(1e-6, c.effective_price_tl ?? refEf);
      const fAge = clamp(c.invoice_age_days ?? 30, 0, 90);
      const raw = [
        clamp((refEf - ef) / Math.max(1e-6, refEf), -0.5, 0.5),
        clamp((ef - minEf) / Math.max(1e-6, minEf), 0, 0.5),
        clamp((meanEf - ef) / Math.max(1e-6, meanEf), -0.5, 0.5),
        clamp(c.vade_gun / 90, 0, 1),
        Math.max(0, 1 - Math.max(0, c.teslimat_suresi_gun - 1) / 8),
        Math.max(0, 1 - c.gecikme_olasiligi / 0.35),
        Math.max(0, 1 - c.fire_orani / 0.06),
        Math.max(0, 1 - fAge / 90),
        clamp(c.distance_km / Math.max(1, c.service_radius_km), 0, 1.5),
        clamp(c.moq_birim / Math.max(1, maxStok), 0, 1.5),
        clamp(c.stockout_count / 3, 0, 1),
        Math.log1p(Math.max(0, c.referrals_7d)) / 3,
        segK,
        segO,
        segB,
        butceBaskisi,
        notFiyat,
        notVade,
        notHiz,
        notKalite,
      ];
      const x = raw.map((v, i) => (v - feat_mean[i]) / feat_std[i]);
      const h1 = layernormGelu(linear(x, layers.l0_weight, layers.l0_bias), layers.ln1_weight, layers.ln1_bias);
      const h2 = layernormGelu(linear(h1, layers.l4_weight, layers.l4_bias), layers.ln5_weight, layers.ln5_bias);
      let z = layers.l7_bias[0];
      const w7 = layers.l7_weight[0];
      for (let i = 0; i < h2.length; i++) z += h2[i] * w7[i];
      return z;
    });

    const tSafe = Math.max(0.05, req.temperature);
    const zMax = Math.max(...logits);
    const exps = logits.map((z) => Math.exp(clamp((z - zMax) / tSafe, -60, 0)));
    const tot = exps.reduce((a, b) => a + b, 0);

    const scored: MuseCandidateItem[] = known
      .map((c, idx) => {
        const p = exps[idx] / tot;
        return {
          ...c,
          probability: Math.round(p * 1_000_000) / 1_000_000,
          probability_pct: Math.round(p * 10000) / 100,
          saving_pct_vs_current:
            Math.round(((refEf - (c.effective_price_tl ?? refEf)) / Math.max(1e-6, refEf)) * 10000) / 100,
        };
      })
      .sort((a, b) => (b.probability ?? 0) - (a.probability ?? 0));

    let seedState = (req.seed ?? (Date.now() & 0xfffffff)) >>> 0;
    const nextRand = () => {
      seedState = (Math.imul(seedState, 1664525) + 1013904223) >>> 0;
      return seedState / 4294967296;
    };

    const dbCount = Math.min(exploration.length ? 5 : 6, scored.length);
    const pool = scored.map((r) => ({ item: r, w: Math.max(0, r.probability ?? 0) }));
    const selected: MuseCandidateItem[] = [];
    for (let k = 0; k < dbCount && pool.length > 0; k++) {
      const sumW = pool.reduce((a, b) => a + b.w, 0);
      let r = nextRand() * sumW;
      let pick = pool.length - 1;
      for (let i = 0; i < pool.length; i++) {
        r -= pool[i].w;
        if (r <= 0) {
          pick = i;
          break;
        }
      }
      selected.push({ ...pool.splice(pick, 1)[0].item, slot_type: "db" });
    }

    if (exploration.length > 0) {
      exploration.sort((a, b) => a.referrals_7d - b.referrals_7d || a.distance_km - b.distance_km);
      const topPool = exploration.slice(0, Math.min(4, exploration.length));
      const pickExp = topPool[Math.floor(nextRand() * topPool.length)];
      selected.push({ ...pickExp, slot_type: "kesif", probability_pct: 0, saving_pct_vs_current: null });
    }

    const totalPool = known.length + exploration.length;
    return {
      material: {
        id: mat.id,
        sku: mat.sku,
        name: mat.name,
        category: mat.category,
        unit: mat.unit,
        current_price_tl: mat.currentPrice / 100,
      },
      ref_effective_price_tl: Math.round(refEf * 100) / 100,
      db_coverage: {
        fresh_in_range: known.length,
        exploration_in_range: exploration.length,
        cooldown_excluded: cooldownExcluded,
        total_carrying_product: totalPool,
        coverage_pct: Math.round((known.length / Math.max(1, totalPool)) * 1000) / 10,
      },
      selected_5_plus_1: selected,
      all_db_probabilities: scored,
    };
  }

  collectQuotes(
    w: Workspace,
    materialId: string,
    qty: number,
    refEffInput: number,
    selected: SlotQuoteInput[],
  ): MuseCollectPayload {
    this.ensureInit(w);
    const mat = w.materials.find((m) => m.id === materialId);
    if (!mat) throw new Error("Malzeme bulunamadı.");
    const refEff = refEffInput > 0 ? refEffInput : (mat.currentPrice / 100) * 1.03;
    const reqId = `DREQ-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;
    const nowIso = new Date().toISOString();
    const results: MuseQuoteResult[] = [];
    const dbUpdated: string[] = [];
    const cooldownTriggered: string[] = [];

    for (const slot of selected) {
      const sup = w.suppliers.find((s) => s.id === slot.supplier_id);
      if (!sup) continue;
      const existing = this.offers.get(this.key(sup.id, mat.id));
      const vade = slot.vade_gun ?? existing?.vade_gun ?? 30;
      const dlv = slot.delivery_days ?? existing?.delivery_days ?? Math.max(1, mat.stock.leadDays);
      const availQty = slot.available_qty ?? existing?.stock_qty ?? 600;
      const inStock = slot.in_stock !== undefined && slot.in_stock !== null ? slot.in_stock && availQty >= qty * 0.25 : availQty >= qty * 0.5;
      const quoteId = `DQ-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;

      if (!inStock) {
        const cdIso = new Date(Date.now() + 4 * 86400_000).toISOString();
        this.offers.set(this.key(sup.id, mat.id), {
          unit_price_tl: existing?.unit_price_tl ?? null,
          vade_gun: vade,
          delivery_days: dlv,
          stock_qty: 0,
          moq_qty: existing?.moq_qty ?? 100,
          invoice_updated_at: existing?.invoice_updated_at ?? null,
          cooldown_until: cdIso,
          stockout_count: (existing?.stockout_count ?? 0) + 1,
          source: "stockout_report",
        });
        this.recentQuotes.unshift({
          id: quoteId,
          request_id: reqId,
          supplier_id: sup.id,
          supplier_name: sup.name,
          material_id: mat.id,
          material_sku: mat.sku,
          material_name: mat.name,
          slot_type: slot.slot_type,
          probability_pct: slot.probability_pct,
          requested_qty: qty,
          quoted_unit_price_tl: null,
          effective_price_tl: null,
          vade_gun: vade,
          delivery_days: dlv,
          in_stock: false,
          status: "stockout",
          created_at: nowIso,
        });
        cooldownTriggered.push(sup.id);
        results.push({
          quote_id: quoteId,
          supplier_id: sup.id,
          name: sup.name,
          city: sup.city,
          slot_type: slot.slot_type,
          probability_pct: slot.probability_pct,
          in_stock: false,
          available_qty: availQty,
          quoted_unit_price_tl: null,
          effective_price_tl: null,
          vade_gun: vade,
          delivery_days: dlv,
          saving_tl: null,
          saving_pct: null,
          status: "stockout",
        });
        continue;
      }

      const listPrice =
        slot.quoted_unit_price_tl !== undefined && slot.quoted_unit_price_tl !== null
          ? slot.quoted_unit_price_tl
          : Math.round(
              (existing?.unit_price_tl ?? (mat.currentPrice / 100) * (0.93 + Math.random() * 0.12)) * 100,
            ) / 100;
      const quoted =
        slot.quoted_unit_price_tl !== undefined && slot.quoted_unit_price_tl !== null
          ? listPrice
          : Math.round(volumeDiscountPrice(listPrice, qty) * 100) / 100;
      const fire = clamp((sup.history?.defects ?? 1.2) / 100, 0.002, 0.08);
      const delay = clamp((100 - (sup.history?.onTime ?? 91)) / 100, 0.02, 0.35);
      const eff = effectivePrice(quoted, vade, fire, delay);
      const savingTl = Math.round((refEff - eff) * qty * 100) / 100;
      const savingPct = Math.round(((refEff - eff) / Math.max(1e-6, refEff)) * 10000) / 100;

      this.offers.set(this.key(sup.id, mat.id), {
        unit_price_tl: listPrice,
        vade_gun: vade,
        delivery_days: dlv,
        stock_qty: availQty,
        moq_qty: existing?.moq_qty ?? 100,
        invoice_updated_at: nowIso,
        cooldown_until: null,
        stockout_count: 0,
        source: "quote_feedback",
      });
      this.recentQuotes.unshift({
        id: quoteId,
        request_id: reqId,
        supplier_id: sup.id,
        supplier_name: sup.name,
        material_id: mat.id,
        material_sku: mat.sku,
        material_name: mat.name,
        slot_type: slot.slot_type,
        probability_pct: slot.probability_pct,
        requested_qty: qty,
        quoted_unit_price_tl: quoted,
        effective_price_tl: eff,
        vade_gun: vade,
        delivery_days: dlv,
        in_stock: true,
        status: "quoted",
        created_at: nowIso,
      });
      dbUpdated.push(sup.id);
      results.push({
        quote_id: quoteId,
        supplier_id: sup.id,
        name: sup.name,
        city: sup.city,
        slot_type: slot.slot_type,
        probability_pct: slot.probability_pct,
        in_stock: true,
        available_qty: availQty,
        quoted_unit_price_tl: quoted,
        list_unit_price_tl: listPrice,
        effective_price_tl: eff,
        vade_gun: vade,
        delivery_days: dlv,
        saving_tl: savingTl,
        saving_pct: savingPct,
        status: "quoted",
      });
    }

    results.sort(
      (a, b) =>
        Number(a.in_stock === false) - Number(b.in_stock === false) ||
        (a.effective_price_tl ?? 1e9) - (b.effective_price_tl ?? 1e9),
    );
    return { request_id: reqId, ref_effective_price_tl: refEff, quotes: results, db_updated: dbUpdated, cooldown_triggered: cooldownTriggered };
  }

  acceptQuote(quoteId: string) {
    const found = this.recentQuotes.find((q) => q.id === quoteId);
    if (found) found.status = "accepted";
    return { accepted_quote_id: quoteId, status: "accepted", purchase_id: null, recorded_in_ledger: false };
  }

  upsertOffer(supplierId: string, materialId: string, price: number, stock: number, vade: number, dlv: number, moq: number) {
    this.offers.set(this.key(supplierId, materialId), {
      unit_price_tl: Math.round(price * 100) / 100,
      vade_gun: vade,
      delivery_days: dlv,
      stock_qty: stock,
      moq_qty: moq,
      invoice_updated_at: new Date().toISOString(),
      cooldown_until: null,
      stockout_count: 0,
      source: "manual_erp",
    });
  }
}

"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { url } from "../api";
import { Action, Badge, PageHead, Panel } from "../components/ui";
import { useIndustrial } from "../context";
import { money, num } from "../format";
import {
  DemoMuseStore,
  type MuseCatalogPayload,
  type MuseCollectPayload,
  type MuseRecommendPayload,
  type SlotQuoteInput,
} from "../muse-client";

const QUICK_PRIORITIES = [
  "en dusuk fiyat oncelikli",
  "acil teslimat hiz oncelikli",
  "vade ve nakit oncelikli",
  "kalite ve dusuk fire oncelikli",
];

type QuoteDraft = {
  price: string;
  vade: string;
  delivery: string;
  inStock: boolean;
};

function fmtTL(val: number | null | undefined): string {
  if (val === null || val === undefined) return "—";
  return money(Math.round(val * 100), 2);
}

export function RecommendScreen() {
  const { data: w, mode, apiBase, refresh } = useIndustrial();
  const [demoStore] = useState(() => new DemoMuseStore());

  const [catalog, setCatalog] = useState<MuseCatalogPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [materialId, setMaterialId] = useState("");
  const [quantity, setQuantity] = useState("150");
  const [currentEffPrice, setCurrentEffPrice] = useState("");
  const [segment, setSegment] = useState<"kucuk" | "orta" | "buyuk">("orta");
  const [city, setCity] = useState("Bursa");
  const [remainingBudget, setRemainingBudget] = useState("180000");
  const [priorityNote, setPriorityNote] = useState("en dusuk fiyat oncelikli");
  const [temperature, setTemperature] = useState("1.0");

  const [rec, setRec] = useState<MuseRecommendPayload | null>(null);
  const [checkedIds, setCheckedIds] = useState<string[]>([]);
  const [drafts, setDrafts] = useState<Record<string, QuoteDraft>>({});
  const [quoteBundle, setQuoteBundle] = useState<MuseCollectPayload | null>(null);
  const [showAllDb, setShowAllDb] = useState(false);
  const [showPriceDb, setShowPriceDb] = useState(false);

  const [editSupId, setEditSupId] = useState("");
  const [editPrice, setEditPrice] = useState("");
  const [editStock, setEditStock] = useState("600");
  const [editVade, setEditVade] = useState("30");
  const [editDelivery, setEditDelivery] = useState("5");

  const applyCatalogDefaults = useCallback(
    (data: MuseCatalogPayload) => {
      setCatalog(data);
      setMaterialId((prev) => {
        const chosen = data.materials.find((m) => m.id === prev) ?? data.materials[0];
        if (!chosen) return prev;
        if (!prev || prev !== chosen.id) {
          setCurrentEffPrice(String(Math.round(chosen.current_price_tl * 1.03 * 100) / 100));
          setEditPrice(String(chosen.current_price_tl));
          setEditDelivery(String(chosen.lead_days));
          setQuantity(String(Math.max(100, chosen.minimum_order || 100)));
        }
        return chosen.id;
      });
      setCity((prev) => (data.cities.includes(prev) ? prev : data.cities[0] ?? prev));
      setEditSupId((prev) =>
        data.suppliers.some((s) => s.id === prev) ? prev : data.suppliers[0]?.id ?? "",
      );
    },
    [],
  );

  const loadCatalogData = useCallback(async (): Promise<{
    data?: MuseCatalogPayload;
    err?: string;
  }> => {
    if (mode === "mock") {
      await Promise.resolve();
      if (!w) return {};
      try {
        return { data: demoStore.getCatalog(w) };
      } catch (err) {
        return { err: err instanceof Error ? err.message : "Demo kataloğu yüklenemedi." };
      }
    }

    try {
      const resp = await fetch(url("/api/v2/industrial/muse/catalog", apiBase), {
        credentials: "include",
        cache: "no-store",
      });
      const payload = await resp.json().catch(() => null);
      if (!resp.ok) {
        return { err: payload?.detail || "Veritabanı kataloğu alınamadı." };
      }
      return { data: payload as MuseCatalogPayload };
    } catch (err) {
      return { err: err instanceof Error ? err.message : "Bağlantı hatası" };
    }
  }, [apiBase, demoStore, mode, w]);

  const refreshCatalog = useCallback(async () => {
    setError(null);
    const res = await loadCatalogData();
    if (res.data) applyCatalogDefaults(res.data);
    if (res.err) setError(res.err);
    setLoading(false);
  }, [applyCatalogDefaults, loadCatalogData]);

  useEffect(() => {
    let active = true;
    void loadCatalogData().then((res) => {
      if (!active) return;
      if (res.data) applyCatalogDefaults(res.data);
      if (res.err) setError(res.err);
      else setError(null);
      setLoading(false);
    });
    return () => {
      active = false;
    };
  }, [applyCatalogDefaults, loadCatalogData]);

  function onMaterialChange(newMid: string) {
    setMaterialId(newMid);
    setRec(null);
    setQuoteBundle(null);
    const m = catalog?.materials.find((x) => x.id === newMid);
    if (m) {
      setCurrentEffPrice(String(Math.round(m.current_price_tl * 1.03 * 100) / 100));
      setEditPrice(String(m.current_price_tl));
      setEditDelivery(String(m.lead_days));
      setQuantity(String(Math.max(100, m.minimum_order || 100)));
    }
  }

  function seedDraftsFromSelection(payload: MuseRecommendPayload) {
    const nextDrafts: Record<string, QuoteDraft> = {};
    for (const item of payload.selected_5_plus_1) {
      nextDrafts[item.supplier_id] = {
        price: item.unit_price_tl !== null ? String(item.unit_price_tl) : "",
        vade: String(item.vade_gun),
        delivery: String(item.teslimat_suresi_gun),
        inStock: true,
      };
    }
    setDrafts(nextDrafts);
  }

  async function runRecommend(seedOverride?: number) {
    if (!materialId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    setQuoteBundle(null);
    const body = {
      material_id: materialId,
      quantity: Number(quantity) || 100,
      current_effective_price_tl: Number(currentEffPrice) || 0,
      segment,
      city,
      remaining_budget_tl: Number(remainingBudget) || 0,
      priority_note: priorityNote,
      temperature: Number(temperature) || 1.0,
      seed: seedOverride ?? null,
    };

    try {
      let payload: MuseRecommendPayload;
      if (mode === "mock") {
        if (!w) throw new Error("Çalışma alanı yüklenmedi.");
        payload = demoStore.recommend(w, body);
      } else {
        const resp = await fetch(url("/api/v2/industrial/muse/recommend", apiBase), {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        const data = await resp.json().catch(() => null);
        if (!resp.ok) throw new Error(data?.detail || "Öneri hesaplanamadı.");
        payload = data as MuseRecommendPayload;
      }
      setRec(payload);
      setCheckedIds(payload.selected_5_plus_1.map((x) => x.supplier_id));
      seedDraftsFromSelection(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Öneri hatası");
    } finally {
      setBusy(false);
    }
  }

  async function collectQuotes() {
    if (!rec || !checkedIds.length) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const byId = new Map(rec.selected_5_plus_1.map((x) => [x.supplier_id, x]));
      rec.all_db_probabilities.forEach((x) => {
        if (!byId.has(x.supplier_id)) byId.set(x.supplier_id, x);
      });

      const selected: SlotQuoteInput[] = checkedIds.map((sid) => {
        const item = byId.get(sid);
        const draft = drafts[sid];
        const parsedPrice = draft?.price.trim() ? Number(draft.price) : null;
        const parsedVade = draft?.vade.trim() ? Number(draft.vade) : null;
        const parsedDlv = draft?.delivery.trim() ? Number(draft.delivery) : null;
        return {
          supplier_id: sid,
          slot_type: item?.slot_type === "kesif" ? "kesif" : "db",
          probability_pct: item?.probability_pct ?? 0,
          quoted_unit_price_tl: parsedPrice && parsedPrice > 0 ? parsedPrice : null,
          vade_gun: parsedVade !== null && Number.isFinite(parsedVade) ? parsedVade : null,
          delivery_days: parsedDlv && parsedDlv >= 1 ? parsedDlv : null,
          in_stock: draft ? draft.inStock : true,
        };
      });

      const reqQty = Number(quantity) || 100;
      const refEff = Number(currentEffPrice) || 0;
      let res: MuseCollectPayload;

      if (mode === "mock") {
        if (!w) throw new Error("Çalışma alanı hazır değil.");
        res = demoStore.collectQuotes(w, materialId, reqQty, refEff, selected);
      } else {
        const resp = await fetch(url("/api/v2/industrial/muse/quotes/collect", apiBase), {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            material_id: materialId,
            quantity: reqQty,
            current_effective_price_tl: refEff,
            selected,
          }),
        });
        const data = await resp.json().catch(() => null);
        if (!resp.ok) throw new Error(data?.detail || "Teklifler alınamadı.");
        res = data as MuseCollectPayload;
      }

      setQuoteBundle(res);
      const msgs: string[] = [];
      if (res.db_updated.length) {
        msgs.push(`${res.db_updated.length} tedarikçinin güncel teklifi sistem DB'ye işlendi`);
      }
      if (res.cooldown_triggered.length) {
        msgs.push(`Stok-yok bildiren ${res.cooldown_triggered.join(", ")} için 4 günlük soğutma uygulandı`);
      }
      if (msgs.length) setNotice(msgs.join(" · ") + ".");
      await refreshCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Teklif alma hatası");
    } finally {
      setBusy(false);
    }
  }

  async function acceptQuote(quoteId: string) {
    setBusy(true);
    setError(null);
    try {
      let recorded = false;
      let purchaseId: string | null = null;
      if (mode === "mock") {
        demoStore.acceptQuote(quoteId);
      } else {
        const resp = await fetch(
          url(`/api/v2/industrial/muse/quotes/${encodeURIComponent(quoteId)}/accept`, apiBase),
          { method: "POST", credentials: "include" },
        );
        const data = await resp.json().catch(() => null);
        if (!resp.ok) throw new Error(data?.detail || "Teklif onaylanamadı.");
        recorded = Boolean(data?.recorded_in_ledger);
        purchaseId = data?.purchase_id ?? null;
      }

      setQuoteBundle((prev) =>
        prev
          ? {
              ...prev,
              quotes: prev.quotes.map((q) => (q.quote_id === quoteId ? { ...q, status: "accepted" } : q)),
            }
          : null,
      );
      setNotice(
        recorded && purchaseId
          ? `Teklif onaylandı ve ${purchaseId} numaralı alım kaydı Pusula defterine yazıldı.`
          : "Teklif onaylandı ve tedarikçi yönlendirme geçmişine işlendi.",
      );
      await refreshCatalog();
      if (recorded) await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Onay hatası");
    } finally {
      setBusy(false);
    }
  }

  async function saveDbPrice(e: FormEvent) {
    e.preventDefault();
    if (!editSupId || !materialId) return;
    setBusy(true);
    setError(null);
    try {
      if (mode === "mock") {
        demoStore.upsertOffer(
          editSupId,
          materialId,
          Number(editPrice),
          Number(editStock),
          Number(editVade),
          Number(editDelivery),
          100,
        );
      } else {
        const resp = await fetch(url("/api/v2/industrial/muse/offers/upsert", apiBase), {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            supplier_id: editSupId,
            material_id: materialId,
            unit_price_tl: Number(editPrice),
            stock_qty: Number(editStock),
            vade_gun: Number(editVade),
            delivery_days: Number(editDelivery),
            moq_qty: 100,
            reset_cooldown: true,
          }),
        });
        const data = await resp.json().catch(() => null);
        if (!resp.ok) throw new Error(data?.detail || "Kayıt güncellenemedi.");
      }
      setNotice(`${editSupId} × ${materialId} teklif/stok kaydı sistem veritabanına kaydedildi.`);
      await refreshCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : "DB kayıt hatası");
    } finally {
      setBusy(false);
    }
  }

  const productOffers = (catalog?.offers ?? []).filter((o) => o.material_id === materialId);
  const supById = new Map((catalog?.suppliers ?? []).map((s) => [s.id, s]));

  return (
    <>
      <PageHead
        label="MUSE 5+1 TEDARİK MOTORU · SİSTEM DB"
        title="Şirket malzemeleri ve tedarikçileri üzerinden 5+1 Muse önerisi"
        sub={
          catalog
            ? `${catalog.company.name} (${catalog.company.location}) · Sistem DB: ${catalog.stats.material_count} malzeme, ${catalog.stats.supplier_count} tedarikçi, %${catalog.stats.db_coverage_pct} fiyat kapsaması · KL=${catalog.model_metrics.val_kl_loss ?? "0.036"}`
            : "Pusula şirket veritabanı yükleniyor..."
        }
      />

      {error && (
        <div role="alert" className="ix-notice warning">
          {error}
        </div>
      )}
      {notice && <div className="ix-notice">{notice}</div>}

      <Panel>
        <div className="ix-label">1. ŞİRKET MALZEMESİ VE SATIN ALMA TERCİHİ</div>
        <div className="ix-muse-form-grid">
          <label className="ix-muse-field">
            Malzeme (Pusula ERP)
            <select value={materialId} onChange={(e) => onMaterialChange(e.target.value)} disabled={loading}>
              {(catalog?.materials ?? []).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.sku} · {m.name} ({m.current_price_tl.toLocaleString("tr")} TL/{m.unit})
                </option>
              ))}
            </select>
          </label>
          <label className="ix-muse-field">
            İstenen Miktar
            <input type="number" min="1" step="1" value={quantity} onChange={(e) => setQuantity(e.target.value)} />
          </label>
          <label className="ix-muse-field">
            Mevcut Efektif Fiyat (TL)
            <input type="number" min="0.5" step="0.5" value={currentEffPrice} onChange={(e) => setCurrentEffPrice(e.target.value)} />
          </label>
          <label className="ix-muse-field">
            Şirket Segmenti
            <select value={segment} onChange={(e) => setSegment(e.target.value as "kucuk" | "orta" | "buyuk")}>
              <option value="kucuk">Küçük İşletme</option>
              <option value="orta">Orta Ölçekli Sanayi</option>
              <option value="buyuk">Büyük İşletme</option>
            </select>
          </label>
          <label className="ix-muse-field">
            Teslimat Şehri
            <select value={city} onChange={(e) => setCity(e.target.value)}>
              {(catalog?.cities ?? ["Bursa"]).map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <label className="ix-muse-field">
            Kalan Bütçe (TL)
            <input type="number" min="0" step="1000" value={remainingBudget} onChange={(e) => setRemainingBudget(e.target.value)} />
          </label>
          <label className="ix-muse-field">
            Öncelik Notu
            <input type="text" value={priorityNote} onChange={(e) => setPriorityNote(e.target.value)} />
          </label>
          <label className="ix-muse-field">
            Softmax Sıcaklık (T)
            <input type="number" min="0.1" max="3" step="0.1" value={temperature} onChange={(e) => setTemperature(e.target.value)} />
          </label>
        </div>

        <div className="ix-chips" style={{ marginTop: 12 }}>
          {QUICK_PRIORITIES.map((q) => (
            <Action key={q} aria-pressed={priorityNote === q} onClick={() => setPriorityNote(q)}>
              {q}
            </Action>
          ))}
        </div>

        <div className="ix-actions" style={{ marginTop: 14 }}>
          <Action primary disabled={busy || loading || !materialId} onClick={() => void runRecommend()}>
            {busy ? "Hesaplanıyor..." : "Muse 5+1 Öner"}
          </Action>
          {rec && (
            <Action disabled={busy} onClick={() => void runRecommend(Math.floor(Math.random() * 100000))}>
              Yeniden Örnekle (5+1)
            </Action>
          )}
          <Action onClick={() => setShowPriceDb((v) => !v)}>
            {showPriceDb ? "Tedarikçi Fiyat Tablosunu Gizle" : `Sistem Tedarikçi Tekliflerini Gör (${productOffers.length})`}
          </Action>
        </div>
      </Panel>

      {rec && (
        <Panel>
          <div className="ix-between">
            <div>
              <div className="ix-label">2. ÖNERİLEN 5 + 1 ŞİRKET TEDARİKÇİLERİ</div>
              <h2>
                {rec.material.sku} · {rec.material.name} · Referans {fmtTL(rec.ref_effective_price_tl)}
              </h2>
              <p>
                {rec.db_coverage.fresh_in_range} taze DB tedarikçisi + {rec.db_coverage.exploration_in_range} keşif adayı · DB Kapsaması %{rec.db_coverage.coverage_pct}
                {rec.db_coverage.cooldown_excluded.length > 0 &&
                  ` · Soğutmada elenen: ${rec.db_coverage.cooldown_excluded.join(", ")}`}
              </p>
            </div>
            <Action primary disabled={busy || !checkedIds.length} onClick={() => void collectQuotes()}>
              Seçilen {checkedIds.length} Firmadan Teklif Al →
            </Action>
          </div>

          <div className="ix-list" style={{ marginTop: 12 }}>
            {rec.selected_5_plus_1.map((c) => {
              const isChecked = checkedIds.includes(c.supplier_id);
              const isKesif = c.slot_type === "kesif";
              const draft = drafts[c.supplier_id] ?? { price: "", vade: String(c.vade_gun), delivery: String(c.teslimat_suresi_gun), inStock: true };
              return (
                <div className="ix-row" key={c.supplier_id} style={{ flexWrap: "wrap", gap: 10 }}>
                  <input
                    type="checkbox"
                    checked={isChecked}
                    onChange={(e) =>
                      setCheckedIds(
                        e.target.checked
                          ? [...checkedIds, c.supplier_id]
                          : checkedIds.filter((id) => id !== c.supplier_id),
                      )
                    }
                  />
                  <div className="grow">
                    <b>
                      {c.name} {c.is_incumbent ? "· (Mevcut Tedarikçi)" : ""}
                    </b>
                    <small>
                      {c.city} ({num(c.distance_km, 0)} km) · {c.category} · {c.vade_gun}g vade · {c.teslimat_suresi_gun}g teslim · 7g Yük: {c.referrals_7d}
                    </small>
                  </div>
                  {isKesif ? (
                    <Badge tone="blue">+1 Keşif Slotu</Badge>
                  ) : (
                    <div className="ix-muse-prob">
                      <div className="ix-muse-prob-track">
                        <div className="ix-muse-prob-fill" style={{ width: `${Math.min(100, c.probability_pct * 2.2)}%` }} />
                      </div>
                      <b>%{c.probability_pct.toFixed(1)}</b>
                    </div>
                  )}
                  <div style={{ minWidth: 110, textAlign: "right" }}>
                    <b>{c.effective_price_tl !== null ? fmtTL(c.effective_price_tl) : "Fiyat bilinmiyor"}</b>
                    {c.saving_pct_vs_current !== null && (
                      <small style={{ color: c.saving_pct_vs_current >= 0 ? "var(--ix-green)" : "var(--ix-red)" }}>
                        {c.saving_pct_vs_current >= 0 ? "+" : ""}
                        %{c.saving_pct_vs_current.toFixed(1)} fark
                      </small>
                    )}
                  </div>
                  {isChecked && (
                    <div style={{ display: "flex", gap: 6, alignItems: "center", width: "100%", paddingLeft: 26, fontSize: 12 }}>
                      <span>Gelen Teklif (TL):</span>
                      <input
                        type="number"
                        step="0.1"
                        placeholder="Oto / DB"
                        style={{ width: 92, padding: "4px 6px" }}
                        value={draft.price}
                        onChange={(e) =>
                          setDrafts((prev) => ({ ...prev, [c.supplier_id]: { ...draft, price: e.target.value } }))
                        }
                      />
                      <span>Vade(g):</span>
                      <input
                        type="number"
                        style={{ width: 56, padding: "4px 6px" }}
                        value={draft.vade}
                        onChange={(e) =>
                          setDrafts((prev) => ({ ...prev, [c.supplier_id]: { ...draft, vade: e.target.value } }))
                        }
                      />
                      <span>Teslim(g):</span>
                      <input
                        type="number"
                        style={{ width: 52, padding: "4px 6px" }}
                        value={draft.delivery}
                        onChange={(e) =>
                          setDrafts((prev) => ({ ...prev, [c.supplier_id]: { ...draft, delivery: e.target.value } }))
                        }
                      />
                      <label style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
                        <input
                          type="checkbox"
                          checked={draft.inStock}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [c.supplier_id]: { ...draft, inStock: e.target.checked } }))
                          }
                        />
                        Stok var
                      </label>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <div className="ix-actions" style={{ marginTop: 12 }}>
            <Action onClick={() => setShowAllDb((v) => !v)}>
              {showAllDb
                ? "Tüm DB Olasılıklarını Gizle"
                : `Tüm Sistem DB Olasılık Dağılımını Gör (${rec.all_db_probabilities.length} firma • toplam %100)`}
            </Action>
          </div>

          {showAllDb && (
            <div className="ix-scroll" style={{ marginTop: 10 }}>
              <table>
                <thead>
                  <tr>
                    <th>Tedarikçi</th>
                    <th>Şehir</th>
                    <th>Efektif Fiyat</th>
                    <th>Vade</th>
                    <th>Teslim</th>
                    <th>Kaynak</th>
                    <th>Seçilme %</th>
                  </tr>
                </thead>
                <tbody>
                  {rec.all_db_probabilities.map((row) => (
                    <tr key={row.supplier_id}>
                      <td>
                        <b>{row.name}</b>
                      </td>
                      <td>{row.city}</td>
                      <td>{fmtTL(row.effective_price_tl)}</td>
                      <td>{row.vade_gun}g</td>
                      <td>{row.teslimat_suresi_gun}g</td>
                      <td>{row.source}</td>
                      <td>
                        <b>%{row.probability_pct.toFixed(2)}</b>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}

      {quoteBundle && (
        <Panel>
          <div className="ix-label">3. TOPLANAN TEKLİFLER &amp; SATIN ALMA ONAYI</div>
          <h2>Efektif maliyete göre sıralama · {quoteBundle.quotes.length} yanıt</h2>
          <div className="ix-list" style={{ marginTop: 12 }}>
            {quoteBundle.quotes.map((q, idx) => (
              <div className="ix-row" key={q.quote_id}>
                <div className="grow">
                  <b>
                    {idx === 0 && q.in_stock ? "★ " : ""}
                    {q.name}
                  </b>
                  <small>
                    {q.city} · Slot: {q.slot_type === "kesif" ? "+1 Keşif" : `DB (%${q.probability_pct.toFixed(1)})`} · {q.vade_gun}g vade · {q.delivery_days}g teslim · Stok: {q.in_stock ? `${q.available_qty} br` : "STOK YOK"}
                  </small>
                </div>
                {q.in_stock ? (
                  <>
                    <div style={{ textAlign: "right", minWidth: 145 }}>
                      <b>{fmtTL(q.effective_price_tl)} ef.</b>
                      <small style={{ color: (q.saving_tl ?? 0) >= 0 ? "var(--ix-green)" : "var(--ix-red)" }}>
                        Liste {fmtTL(q.quoted_unit_price_tl)} · {(q.saving_tl ?? 0) >= 0 ? "+" : ""}
                        {fmtTL(q.saving_tl)} (%{(q.saving_pct ?? 0).toFixed(1)})
                      </small>
                    </div>
                    {q.status === "accepted" ? (
                      <Badge tone="green">Alım Kaydedildi</Badge>
                    ) : (
                      <Action primary={idx === 0} disabled={busy} onClick={() => void acceptQuote(q.quote_id)}>
                        Kabul Et &amp; Alımı Kaydet
                      </Action>
                    )}
                  </>
                ) : (
                  <Badge tone="short">STOK YOK · 4g Soğutma</Badge>
                )}
              </div>
            ))}
          </div>
        </Panel>
      )}

      {showPriceDb && catalog && (
        <Panel>
          <div className="ix-label">SİSTEM VERİTABANI TEDARİKÇİ FİYATLARI ({materialId})</div>
          <form onSubmit={(e) => void saveDbPrice(e)} className="ix-muse-form-grid" style={{ alignItems: "end" }}>
            <label className="ix-muse-field">
              Tedarikçi ({catalog.suppliers.length} firma)
              <select value={editSupId} onChange={(e) => setEditSupId(e.target.value)}>
                {catalog.suppliers.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name} ({s.city})
                  </option>
                ))}
              </select>
            </label>
            <label className="ix-muse-field">
              Birim Fiyat (TL)
              <input type="number" min="0.1" step="0.1" value={editPrice} onChange={(e) => setEditPrice(e.target.value)} />
            </label>
            <label className="ix-muse-field">
              Stok Miktarı
              <input type="number" min="0" step="10" value={editStock} onChange={(e) => setEditStock(e.target.value)} />
            </label>
            <label className="ix-muse-field">
              Vade (Gün)
              <input type="number" min="0" step="15" value={editVade} onChange={(e) => setEditVade(e.target.value)} />
            </label>
            <label className="ix-muse-field">
              Teslim (Gün)
              <input type="number" min="1" step="1" value={editDelivery} onChange={(e) => setEditDelivery(e.target.value)} />
            </label>
            <button type="submit" className="ix-button primary" disabled={busy}>
              Sistem DB’ye Kaydet
            </button>
          </form>

          <div className="ix-scroll" style={{ marginTop: 12 }}>
            <table>
              <thead>
                <tr>
                  <th>Tedarikçi</th>
                  <th>Şehir</th>
                  <th>Kayıtlı Birim Fiyat</th>
                  <th>Stok</th>
                  <th>Vade</th>
                  <th>Kaynak / Durum</th>
                </tr>
              </thead>
              <tbody>
                {productOffers.map((row) => {
                  const s = supById.get(row.supplier_id);
                  return (
                    <tr key={row.supplier_id}>
                      <td>
                        <b>{s?.name ?? row.supplier_name}</b>
                      </td>
                      <td>{row.supplier_city}</td>
                      <td>{row.unit_price_tl !== null ? fmtTL(row.unit_price_tl) : "Fiyat bilinmiyor (+1 keşif adayı)"}</td>
                      <td>{row.stock_qty}</td>
                      <td>{row.vade_gun}g</td>
                      <td>
                        {row.cooldown_until ? (
                          <Badge tone="short">4g Soğutma</Badge>
                        ) : (
                          <Badge tone={row.unit_price_tl !== null ? "green" : "blue"}>{row.source}</Badge>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {catalog && catalog.recent_quotes.length > 0 && (
        <Panel>
          <div className="ix-label">SON SİSTEM TEKLİF &amp; ALIM GEÇMİŞİ</div>
          <div className="ix-scroll" style={{ marginTop: 8 }}>
            <table>
              <thead>
                <tr>
                  <th>Malzeme</th>
                  <th>Tedarikçi</th>
                  <th>Slot</th>
                  <th>Olasılık %</th>
                  <th>Efektif Fiyat</th>
                  <th>Durum</th>
                </tr>
              </thead>
              <tbody>
                {catalog.recent_quotes.slice(0, 8).map((rq) => (
                  <tr key={rq.id}>
                    <td>{rq.material_sku} · {rq.material_name}</td>
                    <td>{rq.supplier_name}</td>
                    <td>{rq.slot_type}</td>
                    <td>%{rq.probability_pct.toFixed(1)}</td>
                    <td>{fmtTL(rq.effective_price_tl)}</td>
                    <td>
                      <Badge tone={rq.status === "accepted" ? "green" : rq.status === "stockout" ? "short" : "neutral"}>
                        {rq.status}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </>
  );
}

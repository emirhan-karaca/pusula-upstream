"use client";

import { useEffect, useState } from "react";
import { z } from "zod";
import { read, url } from "../api";
import { useIndustrial } from "../context";
import { Action, Grid, Panel } from "./ui";

const endpoint = "/api/v2/industrial/model-review";
const citedField = z.object({
  value: z.union([z.string(), z.number()]), source: z.string(),
  verification: z.enum(["both", "deterministic"]).optional(),
});
const resultSchema = z.object({
  id: z.string(), source: z.string(), model: z.string(), state: z.enum(["pending", "ready", "failed"]),
  error: z.string().nullable(), terms: z.record(z.string(), z.union([z.string(), z.number(), z.null()])).optional(),
  transcript: z.string().optional(), check: z.enum(["matched", "incomplete", "conflicting", "no_terms"]).optional(),
  analysisModel: z.string().optional(),
  citedFields: z.record(z.string(), citedField).optional(),
  unresolvedFields: z.record(z.string(), z.string().nullable()).optional(),
});
type Review = z.infer<typeof resultSchema>;
export type ModelSource = { id: string; label: string; kind: "message" | "attachment"; audio?: boolean };
const checkLabel = {
  matched: "Tutarlar tutarlı", incomplete: "Tutar kontrolü için eksik bilgi var", conflicting: "Tutarlar uyuşmuyor",
  no_terms: "Teyit edilebilir koşul bulunamadı",
};
const fieldLabel: Record<string, string> = {
  code: "Ürün kodu", codeQualifier: "Kod eki", alternativeCode: "Alternatif kod",
  quantity: "Miktar", unit: "Birim", unitPrice: "Birim fiyat", currency: "Para birimi",
  delivery: "Teslim tarihi", deliveryDays: "Teslim süresi", deliveryDayType: "Gün türü",
  paymentDays: "Ödeme vadesi", stock: "Stok durumu", stockQuantity: "Stok miktarı", stockUnit: "Stok birimi",
  futureQuantity: "Teslim edilebilir miktar", futureUnit: "Teslim birimi", warranty: "Garanti", returns: "İade",
};
const fieldValue = (key: string, value: string | number) => {
  if (key === "deliveryDays" || key === "paymentDays") return value + " gün";
  if (key === "deliveryDayType") return value === "business" ? "İş günü" : "Takvim günü";
  if (key === "stock") return value === "available" ? "Var" : "Yok";
  if (value === "adet") return "Adet";
  return value;
};

async function submit(target: string, body: object, base?: string) {
  const response = await fetch(url(target, base), {
    method: "POST", credentials: "include", cache: "no-store", signal: AbortSignal.timeout(95000),
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = z.object({ detail: z.string() }).safeParse(data);
    throw new Error(error.success ? error.data.detail : "Model incelemesi tamamlanamadı.");
  }
  return resultSchema.parse(data);
}

function useModelAccess(apiBase?: string) {
  const [available, setAvailable] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void read(endpoint, { signal: controller.signal }, apiBase)
      .then((data) => setAvailable(z.object({ enabled: z.boolean() }).parse(data).enabled))
      .catch(() => {});
    return () => controller.abort();
  }, [apiBase]);
  return available;
}

function Summary({ record }: { record: Review }) {
  const terms = record.terms;
  return <div role="status" className="ix-panel">
    <b>{record.analysisModel ? "Muse Voice ve Muse Glimmer" : record.model.includes("voice") ? "Muse Voice" : "Muse Glimmer"} · Model incelemesi</b>
    {record.state === "pending" && <p>İnceleme sürüyor veya sonuç henüz doğrulanmadı. Aynı kaynak için tekrar ücret alınmaz.</p>}
    {record.error && <p>{record.error}</p>}
    {record.transcript && <details open><summary>Çözümlenen ses</summary><p>{record.transcript}</p></details>}
    {record.check && <p>{checkLabel[record.check]}. Koşulları kaynakla doğrulayın.</p>}
    {record.citedFields && !!Object.keys(record.citedFields).length && (
      <Grid items={Object.entries(record.citedFields).map(([key, field]) => [
        fieldLabel[key] ?? key,
        <div key={key}>
          <b>{fieldValue(key, field.value)}</b>
          <small>“{field.source}”</small>
          {field.verification === "deterministic" && <small>Kuralla doğrulandı</small>}
        </div>,
      ])} />
    )}
    {record.unresolvedFields && !!Object.keys(record.unresolvedFields).length && (
      <details><summary>Teyit bekleyen alanlar</summary>
        <Grid items={Object.entries(record.unresolvedFields).map(([key, source]) => [
          fieldLabel[key] ?? key, source ? `“${source}”` : "Kaynak metinde doğrulanamadı",
        ])} />
      </details>
    )}
    {!record.citedFields && terms && record.check !== "no_terms" && <>
      <Grid items={[
        ["Ürün kodu", terms.code ?? "—"], ["Miktar", [terms.quantity, terms.unit].filter(Boolean).join(" ") || "—"],
        ["Birim fiyat", terms.unitPrice ? [terms.unitPrice, terms.currency].filter(Boolean).join(" ") : "—"],
        ["Teslim", terms.delivery ?? (terms.deliveryDays == null ? "—" : terms.deliveryDays + " gün")],
        ["Vade", terms.paymentDays == null ? "—" : terms.paymentDays + " gün"],
      ]} />
    </>}
  </div>;
}

export function LiveModelReview() {
  const { apiBase } = useIndustrial();
  const available = useModelAccess(apiBase);
  const [excerpt, setExcerpt] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Review | null>(null);
  if (!available) return null;
  return <Panel>
    <h2>Teklif metnini Muse Glimmer ile incele</h2>
    <p>Modelin çıkardığı koşulları kaynak metinle karşılaştırın.</p>
    <form className="ix-approval-form" onSubmit={async (event) => {
      event.preventDefault();
      if (busy || !confirmed) return;
      setBusy(true);
      setResult(null);
      setError("");
      try {
        setResult(await submit(endpoint, { excerpt, confirmed }, apiBase));
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Teklif incelenemedi.");
      } finally {
        setBusy(false);
      }
    }}>
      <label>Teklif metni
        <textarea value={excerpt} maxLength={1600} rows={4} disabled={busy}
          onChange={(event) => { setExcerpt(event.target.value); setConfirmed(false); setResult(null); }} />
      </label>
      <label><input type="checkbox" checked={confirmed} disabled={busy} onChange={(event) => setConfirmed(event.target.checked)} />
        Bu metnin OpenRouter üzerinden Muse Glimmer’a gönderilmesini onaylıyorum.
      </label>
      <Action primary type="submit" disabled={busy || !confirmed || excerpt.trim().length < 10}>
        {busy ? "İnceleniyor…" : "Metni incele"}
      </Action>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && <Summary record={result} />}
  </Panel>;
}

export function ThreadModelReview({ thread, sources, canManage }: { thread: string; sources: ModelSource[]; canManage: boolean }) {
  const { apiBase } = useIndustrial();
  const available = useModelAccess(apiBase);
  const target = endpoint + "/threads/" + encodeURIComponent(thread);
  const [records, setRecords] = useState<Review[]>([]);
  const [id, setId] = useState("");
  const [language, setLanguage] = useState("auto");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const source = sources.find((item) => item.id === id);
  const model = source?.audio ? "Muse Voice ve Muse Glimmer" : "Muse Glimmer";

  useEffect(() => {
    const controller = new AbortController();
    void read(target, { signal: controller.signal }, apiBase)
      .then((data) => setRecords(z.array(resultSchema).parse(data)))
      .catch(() => { if (!controller.signal.aborted) setError("Model inceleme kayıtları yüklenemedi."); });
    return () => controller.abort();
  }, [target, apiBase]);

  if (!records.length && !(available && canManage && sources.length)) return null;
  return <section aria-label="Teklif için model incelemesi">
    <h3>Teklif için model incelemesi</h3>
    {available && canManage && !!sources.length && <form className="ix-approval-form" onSubmit={async (event) => {
      event.preventDefault();
      if (!source || !confirmed || busy) return;
      setBusy(true);
      setError("");
      try {
        const result = await submit(target + "/" + source.kind + "/" + encodeURIComponent(source.id), { confirmed, language }, apiBase);
        setRecords((rows) => [...rows.filter((item) => item.id !== result.id), result]);
        setConfirmed(false);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "Teklif incelenemedi.");
      } finally {
        setBusy(false);
      }
    }}>
      <label>Teklif kaynağı
        <select value={id} disabled={busy} onChange={(event) => {
          setId(event.target.value); setLanguage("auto"); setConfirmed(false);
        }}>
          <option value="">Kaynak seçin</option>
          {sources.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </label>
      {source?.audio && <label>Ses dili
        <select value={language} disabled={busy} onChange={(event) => { setLanguage(event.target.value); setConfirmed(false); }}>
          <option value="auto">Otomatik algıla</option>
          <option value="tr">Türkçe</option>
          <option value="en">İngilizce</option>
        </select>
      </label>}
      {source && <label>
        <input type="checkbox" checked={confirmed} disabled={busy} onChange={(event) => setConfirmed(event.target.checked)} />
        {source.audio
          ? "Sesin Muse Voice’a, dökümün Muse Glimmer’a OpenRouter üzerinden gönderilmesini onaylıyorum."
          : (source.kind === "message" ? "Mesajın ilk 1.600 karakterinin" : "Ek dosyanın") + " OpenRouter üzerinden Muse Glimmer ile incelenmesini onaylıyorum."}
      </label>}
      <Action primary type="submit" disabled={!source || !confirmed || busy}>{busy ? "İnceleniyor…" : model + " ile incele"}</Action>
    </form>}
    {error && <p role="alert">{error}</p>}
    {records.map((record) => <div key={record.id}>
      <small>{sources.find((item) => item.kind + ":" + item.id === record.source)?.label ?? "Tedarikçi kaynağı"}</small>
      <Summary record={record} />
    </div>)}
  </section>;
}

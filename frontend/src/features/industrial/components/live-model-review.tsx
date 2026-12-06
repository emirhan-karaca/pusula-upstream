"use client";

import { useEffect, useState } from "react";
import { z } from "zod";
import { read } from "../api";
import { useIndustrial } from "../context";
import { Action, Grid, Panel } from "./ui";

const endpoint = "/api/v2/industrial/model-review";
const resultSchema = z.object({
  terms: z.object({
    code: z.string().nullable(), quantity: z.string().nullable(), unitPrice: z.string().nullable(),
    currency: z.string().nullable(), delivery: z.string().nullable(), paymentDays: z.number().nullable(),
  }),
  check: z.enum(["matched", "incomplete", "conflicting"]),
});
const checkLabel = {
  matched: "Tutarlar tutarlı",
  incomplete: "Tutar kontrolü için eksik bilgi var",
  conflicting: "Tutarlar uyuşmuyor",
};

export function LiveModelReview() {
  const { apiBase } = useIndustrial();
  const [available, setAvailable] = useState(false);
  const [excerpt, setExcerpt] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<z.infer<typeof resultSchema> | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void read(endpoint, { signal: controller.signal }, apiBase)
      .then((data) => setAvailable(z.object({ enabled: z.boolean() }).parse(data).enabled))
      .catch(() => {});
    return () => controller.abort();
  }, [apiBase]);

  if (!available) return null;
  return (
    <Panel>
      <h2>Teklif metnini Muse Glimmer ile incele</h2>
      <p>Modelin çıkardığı koşulları kaynak metinle karşılaştırın. Bu işlem teklif veya sipariş kaydı oluşturmaz.</p>
      <form className="ix-approval-form" onSubmit={async (event) => {
        event.preventDefault();
        if (busy || !confirmed) return;
        setBusy(true);
        setResult(null);
        setError("");
        try {
          const data = await read(endpoint, {
            method: "POST",
            signal: AbortSignal.timeout(25000),
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ excerpt, confirmed }),
          }, apiBase);
          setResult(resultSchema.parse(data));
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
          Bu metnin model sağlayıcısına gönderilmesini onaylıyorum.
        </label>
        <Action primary type="submit" disabled={busy || !confirmed || excerpt.trim().length < 10}>
          {busy ? "İnceleniyor…" : "Metni incele"}
        </Action>
      </form>
      {error && <p role="alert">{error}</p>}
      {result && <div role="status">
        <p>{checkLabel[result.check]}</p>
        <Grid items={[
          ["Ürün kodu", result.terms.code ?? "—"], ["Miktar", result.terms.quantity ?? "—"],
          ["Birim fiyat", result.terms.unitPrice ? [result.terms.unitPrice, result.terms.currency].filter(Boolean).join(" ") : "—"],
          ["Teslim tarihi", result.terms.delivery ?? "—"], ["Vade", result.terms.paymentDays === null ? "—" : result.terms.paymentDays + " gün"],
        ]} />
      </div>}
    </Panel>
  );
}

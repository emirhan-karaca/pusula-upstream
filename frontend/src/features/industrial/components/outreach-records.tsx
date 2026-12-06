"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { endpoints, read, url } from "../api";
import { useIndustrial } from "../context";
import { presentMessage } from "../message-presentation";
import { supplierDisplayName } from "../supplier-display";
import { Action } from "./ui";

const message = z.object({
  id: z.string(),
  sender: z.enum(["buyer", "supplier"]),
  body: z.string(),
  created_at: z.string(),
  delivery_status: z.enum(["pending", "acknowledged", "unknown", "reconciled"]),
  mime: z.enum(["image/png", "audio/wav"]).nullable(),
  transcript: z.string().nullable(),
  model_analysis: z.object({
    origin: z.enum(["live", "offline_test"]),
    status: z.enum(["review", "failed"]),
    fields: z.record(z.string(), z.union([z.string(), z.number()])),
    action: z.enum(["extract_quote", "request_missing_information", "flag_technical_mismatch", "request_human_review"]).nullish(),
    missingField: z.string().nullish(),
    model: z.string().nullable(),
    finance: z.enum(["matched", "incomplete", "conflicting"]).nullable(),
    missing: z.array(z.string()),
  }).nullish(),
});
const value = z.object({
  status: z.enum(["unknown", "reported", "verified", "conflicting"]),
  value: z.string().nullable(),
  sourceId: z.string().nullable(),
  sourceType: z.enum(["message", "image", "audio"]).nullable(),
});
export const threadSchema = z.object({
  id: z.string(),
  supplier_id: z.string(),
  name: z.string(),
  status: z.string(),
  revision: z.number(),
  round: z.number(),
  messages: message.array(),
  quotes: z
    .object({
      version: z.number(),
      fields: z.record(z.string(), value),
      requested_quantity: z.string(),
      total_try: z.string().nullable(),
    })
    .array(),
  review: z
    .object({
      reason: z.string(),
      message_id: z.string().nullable(),
      action: z.string(),
      resolution: z.enum(["new_approval", "closed", "taken_over"]).nullable(),
    })
    .nullable(),
}).transform((thread) => ({ ...thread, name: supplierDisplayName(thread.name) }));
export type Thread = z.infer<typeof threadSchema>;
export const threadStatus: Record<string, string> = {
  pending_contact: "İlk mesaj bekliyor",
  awaiting_response: "Yanıt bekleniyor",
  response_received: "Yanıt alındı",
  follow_up_required: "Ek bilgi gerekiyor",
  human_review_required: "İnsan incelemesi",
  quote_ready: "Teklif hazır",
  not_eligible: "Kapsam dışı",
  no_response: "Yanıt gelmedi",
  cancelled: "İptal edildi",
  failed: "Başarısız",
};
const fields: Record<string, string> = {
  description:"Açıklama", quantity:"Miktar", unit:"Birim", priceUnit:"Fiyat birimi", specification:"Teknik özellik",
  subtotal:"Ara toplam", total:"Genel toplam",
  code: "Ürün kodu",
  technical: "Teknik uygunluk",
  stock: "Mevcut stok",
  offered: "Teklif edilen miktar",
  unitPrice: "Birim fiyat",
  currency: "Para birimi",
  discountPct: "İskonto (%)",
  vatPct: "KDV (%)",
  freight: "Nakliye",
  minimum: "Minimum sipariş",
  pack: "Paket miktarı",
  delivery: "Teslim tarihi",
  partial: "Kısmi teslimat",
  paymentDays: "Ödeme vadesi (gün)",
  depositPct: "Peşinat (%)",
  warranty: "Garanti",
  returns: "İade",
  validUntil: "Teklif geçerliliği",
  declaredNet: "Bildirilen ara toplam",
};
const labels = {
  unknown: "Bilinmiyor",
  reported: "Tedarikçi bildirdi",
  verified: "Doğrulandı",
  conflicting: "Çelişkili",
};
export const handoffReasons: Record<string, string> = {
  model_review:"Model çıktısı için kaynak kontrolü",
  nda: "Gizlilik sözleşmesi",
  commitment: "Yıllık alım taahhüdü",
  unsafe: "Şüpheli içerik",
  restricted_terms: "İzin dışı ticari koşul",
  request_competitor: "Başka tedarikçinin bilgisi istendi",
  technical_mismatch: "Teknik uyuşmazlık",
  technical_uncertainty: "Teknik uygunluk belirsiz",
  financial_conflict: "Çelişkili tutar",
  late_delivery: "Geç teslimat",
  partial_delivery: "Kısmi teslimat",
  critical_info_missing: "Kritik bilgi eksik",
  currency_review: "Para birimi doğrulanmalı",
  task_budget: "Görev bütçesi doldu",
  message_budget: "Mesaj kotası doldu",
  lot_size: "Sipariş miktarı uygun değil",
};

export function Messages({ rows, path, base }: { rows: Thread["messages"]; path: string; base?: string }) {
  return (
    <>
      {rows.map((m) => {
        const presented = presentMessage(m.body);
        return <div key={m.id} id={"msg-" + m.id} className={"ix-inbox ix-chat-message " + m.sender}>
          <b>{m.sender === "buyer" ? "Satın alma" : "Tedarikçi"}</b>
          <small>
            {new Date(m.created_at).toLocaleString("tr-TR")} ·{" "}
            {m.delivery_status === "acknowledged" ? "Teslim kaydı" : m.delivery_status}
          </small>
          <p>{presented.text}</p>
          {presented.facts.length > 0 && (
            <details className="ix-offer-details">
              <summary>Teklif ayrıntıları · {presented.facts.length} bilgi</summary>
              <dl>
                {presented.facts.map((fact) => <div key={fact.key}><dt>{fact.label}</dt><dd>{fact.value}</dd></div>)}
              </dl>
            </details>
          )}
          {m.mime === "image/png" && (
            <a target="_blank" rel="noreferrer" href={url(path + "/media/" + m.id, base)}>
              Görsel teklif belgesini aç
            </a>
          )}
          {m.mime === "audio/wav" && (
            <>
              <audio controls preload="none" src={url(path + "/media/" + m.id, base)} />
              {m.transcript && <small>{m.model_analysis ? "Model transkripti" : "Sentetik ses dökümü"} · {m.transcript}</small>}
            </>
          )}
          {m.model_analysis && (
            <div>
              <strong>
                {m.model_analysis.origin === "live" ? "Canlı model" : "Çevrimdışı model testi"}
                {m.model_analysis.model && " · " + m.model_analysis.model}
              </strong>
              <p>{m.model_analysis.status === "failed"
                ? "Model analizi tamamlanamadı. Kaynağı inceleyin."
                : "Bildirilen alanlar için uzman kontrolü gerekiyor."}</p>
              {Object.entries(m.model_analysis.fields).map(([key, value]) => (
                <div key={key}>{fields[key] ?? key} · {value}</div>
              ))}
              {m.model_analysis.missing.length > 0 && (
                <small>Bilinmiyor · {m.model_analysis.missing.map(key => fields[key] ?? key).join(", ")}</small>
              )}
              {m.model_analysis.finance === "conflicting" && <p>Belgedeki tutarlar hesapla uyuşmuyor.</p>}
              {m.model_analysis.action === "request_missing_information" && m.model_analysis.missingField && (
                <p>Önerilen takip sorusu · {fields[m.model_analysis.missingField] ?? m.model_analysis.missingField} bilgisini teyit eder misiniz?</p>
              )}
              {m.model_analysis.action === "flag_technical_mismatch" && <p>Teknik uygunluk için uzman kontrolü önerildi.</p>}
            </div>
          )}
        </div>;
      })}
    </>
  );
}

export function OutreachRecords({
  campaign,
  cursor,
  view = "threads",
  supplier,
  canManage = false,
}: {
  campaign: string;
  cursor?: number;
  view?: "threads" | "quotes" | "reviews";
  supplier?: string;
  canManage?: boolean;
}) {
  const { apiBase } = useIndustrial();
  const path = endpoints.campaigns + "/" + encodeURIComponent(campaign);
  const [data, setData] = useState<{ path: string; rows: Thread[]; error?: string }>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    void read(path + "/outreach", { signal: controller.signal }, apiBase)
      .then((d) => {
        if (!controller.signal.aborted) setData({ path, rows: threadSchema.array().parse(d) });
      })
      .catch(() => {
        if (!controller.signal.aborted) setData({ path, rows: [], error: "Görüşme kayıtları yüklenemedi." });
      });
    return () => controller.abort();
  }, [path, cursor, apiBase, refresh]);
  async function resolve(id: string, resolution: "new_approval" | "closed") {
    setPending(true);
    setError("");
    try {
      const { version } = z.object({ version: z.number().int() }).parse(await read(path, {}, apiBase));
      await read(
        path + "/reviews/" + id + "/resolve",
        {
          method: "POST",
          headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
          body: JSON.stringify({ resolution, expectedVersion: version }),
        },
        apiBase,
      );
      setRefresh((n) => n + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Karar kaydedilemedi.");
    } finally {
      setPending(false);
    }
  }
  if (data?.path !== path) return <small role="status">Görüşme kayıtları yükleniyor…</small>;
  if (data.error) return <p role="alert">{data.error}</p>;
  const rows = data.rows.filter(
    (t) =>
      (!supplier || t.supplier_id === supplier) &&
      (view === "reviews" ? !!t.review : view === "quotes" ? t.quotes.length > 0 || t.messages.some(m=>m.model_analysis) : true),
  );
  return (
    <section>
      <h3>
        {view === "quotes"
          ? "Teklif kaynakları"
          : view === "reviews"
            ? "Görüşme incelemeleri"
            : "Sentetik tedarikçi görüşmeleri"}
      </h3>
      {error && <p role="alert">{error}</p>}
      {!rows.length && (
        <small>
          {view === "quotes"
            ? "Kaydedilmiş teklif bulunmuyor."
            : view === "reviews"
              ? "İnceleme kaydı yok."
              : "Bu kapsamda görüşme kaydı yok."}
        </small>
      )}
      {rows.map((t) => (
        <details key={t.id}>
          <summary>
            {t.name} · {threadStatus[t.status] ?? t.status} · {t.messages.length} mesaj
          </summary>
          {t.review && (
            <div className="ix-notice">
              <b>{handoffReasons[t.review.reason] ?? "İnsan incelemesi"}</b>
              <p>{t.review.action}</p>
              {t.review.message_id && <a href={"#msg-" + t.review.message_id}>İlgili mesajı incele</a>}
              {t.review.resolution ? (
                <p>{t.review.resolution === "closed" ? "İnceleme kapatıldı." : t.review.resolution === "taken_over" ? "Planlamacıya devredildi." : "Yeni onay istendi."}</p>
              ) : (
                canManage &&
                view === "reviews" && (
                  <div className="ix-actions">
                    <Action disabled={pending} onClick={() => void resolve(t.id, "closed")}>
                      İncelemeyi kapat
                    </Action>
                    <Action disabled={pending} onClick={() => void resolve(t.id, "new_approval")}>
                      Yeni onay iste
                    </Action>
                  </div>
                )
              )}
            </div>
          )}
          <Messages rows={t.messages} path={path} base={apiBase} />
          {t.quotes.map((q) => (
            <details key={q.version}>
              <summary>
                Teklif sürümü {q.version} · {q.requested_quantity} adet
              </summary>
              <small>Çevrimdışı teklif adaptörü</small>
              <p>
                {q.total_try === null
                  ? "Karşılaştırılabilir TL toplamı bekleniyor."
                  : "KDV dahil toplam · " + q.total_try + " TL"}
              </p>
              <dl>
                {Object.entries(q.fields).map(([key, f]) => (
                  <div key={key}>
                    <dt>{fields[key] ?? key}</dt>
                    <dd>
                      {f.value ?? "—"} · {labels[f.status]}{" "}
                      {f.sourceId && (
                        <a
                          href={
                            f.sourceType === "message"
                              ? "#msg-" + f.sourceId
                              : url(path + "/media/" + f.sourceId, apiBase)
                          }
                        >
                          {f.sourceType === "audio"
                            ? "Ses kaydı"
                            : f.sourceType === "image"
                              ? "Teklif görseli"
                              : "Kaynak mesaj"}
                        </a>
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
            </details>
          ))}
        </details>
      ))}
    </section>
  );
}

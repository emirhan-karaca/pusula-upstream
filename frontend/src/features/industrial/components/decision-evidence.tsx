"use client";

import type { FormEvent } from "react";
import { url } from "../api";
import { campaignPath, factors, type DecisionOffer } from "../decision-api";
import { num, shortDate } from "../format";
import { Action, Grid } from "./ui";

const fields: Record<string, string> = {
  code: "Ürün kodu", technical: "Teknik uygunluk", stock: "Mevcut stok", offered: "Teklif miktarı",
  unit: "Miktar birimi", priceUnit: "Fiyat birimi", unitPrice: "Birim fiyat", currency: "Para birimi",
  discountPct: "İskonto (%)", vatPct: "KDV (%)", freight: "Nakliye", minimum: "Minimum miktar",
  pack: "Paket miktarı", delivery: "Teslim tarihi", partial: "Kısmi teslimat", paymentDays: "Ödeme vadesi (gün)",
  depositPct: "Peşinat (%)", warranty: "Garanti", returns: "İade", validUntil: "Teklif geçerliliği",
  declaredNet: "Belgedeki ara toplam", declaredTotal: "Belgedeki genel toplam",
};
const reasons: Record<string, string> = {
  technical_mismatch: "Teknik gereksinim karşılanmıyor", not_available: "Stok yok",
  insufficient_stock: "Stok veya teklif miktarı yetersiz", partial_delivery: "Tek seferde teslim edilemiyor",
  late_delivery: "Teslim tarihi kampanya son tarihini aşıyor", delivery_in_past: "Teslim tarihi geçmiş",
  lot_size: "Minimum sipariş veya paket miktarı karşılanmıyor", expired: "Teklifin geçerliliği sona ermiş",
  certificate_missing: "Gerekli belge katalogda yok", certificate: "Gerekli belge doğrulanmadı",
  source_missing: "Karşılaştırılabilir teklif kaynağı yok", restricted_review: "Görüşmede ayrı yetki kararı gerekiyor",
  human_confirmation: "Kaynak insan incelemesi bekliyor", financial_conflict: "Finansal değerler mutabık değil",
  financial_range: "Tutar kayıt sınırını aşıyor",
};
const fieldStatus = {
  unknown: "Bilinmiyor", reported: "Kaynakta bildirildi", verified: "Doğrulandı",
  conflicting: "Çelişkili", human_reviewed: "Planlamacı düzeltti",
};
const valueLabels: Record<string, string> = { conforming: "Uygun", different: "Uyumsuz" };
const editable = [
  "code", "technical", "unit", "priceUnit", "stock", "offered", "minimum", "pack", "unitPrice", "currency",
  "discountPct", "vatPct", "freight", "delivery", "paymentDays", "depositPct", "validUntil", "declaredNet", "declaredTotal",
];
export const reasonText = (key: string) => reasons[key] ?? (fields[key] ? fields[key] + " doğrulanmalı" : "Teklif incelenmeli");
export const amountText = (value: string | null | undefined, digits = 2) => value == null ? "—" : num(Number(value), digits);
export const quantityText = (value: string) => Number(value).toLocaleString("tr-TR", { maximumFractionDigits: 6 });
export function tryText(value: string | null | undefined) {
  if (value == null) return "—";
  const [whole, fraction = ""] = value.split(".");
  return BigInt(whole).toLocaleString("tr-TR") + "," + fraction.padEnd(2, "0") + " TL";
}

export function Finance({ offer }: { offer: DecisionOffer }) {
  const a = offer.amounts;
  return a ? (
    <Grid items={[
      ["Miktar × birim fiyat", quantityText(a.quantity) + " × " + tryText(a.unit_price) + " = " + tryText(a.list_subtotal)],
      ["İskonto", tryText(a.discount)], ["Net ara toplam", tryText(a.subtotal)], ["Nakliye", tryText(a.freight)],
      ["KDV matrahı", tryText(a.taxable)], ["KDV %" + amountText(a.vat_rate, 2), tryText(a.tax)],
      ["Genel toplam", tryText(a.total)],
    ]} />
  ) : <p>Finansal hesap için doğrulanmış alanlar eksik.</p>;
}

export function DecisionEvidence({ offer, campaign, base }: { offer: DecisionOffer; campaign: string; base?: string }) {
  const media = (id: string) => url(campaignPath(campaign) + "/media/" + id, base);
  return (
    <>
      <h3>Finansal hesap</h3>
      <Finance offer={offer} />
      <h3>Kararda kullanılan kaynaklar</h3>
      <Grid items={[
        ["Teknik katalog", offer.catalog_source ? offer.catalog_source + (offer.catalog_as_of ? " · " + shortDate(offer.catalog_as_of, true) : "") : "Katalog kanıtı yok"],
        ["Teknik teyit", offer.technical_status === "compatible" ? "Katalogla eşleşti" : offer.technical_status === "incompatible" ? "Katalogla uyuşmuyor" : "Teyit gerekli"],
        ["Gerekli belge", offer.certificate === true ? "Katalogda doğrulandı" : offer.certificate === false ? "Katalogda bulunamadı" : "Belirsiz"],
        ["Performans kaynağı", offer.history ? offer.history.source + " · " + offer.history.id + " · " + offer.history.orders + " sipariş" : "Doğrulanmış geçmiş yok"],
        ["Performans dönemi", offer.history ? shortDate(offer.history.period_start, true) + " – " + shortDate(offer.history.period_end, true) : "—"],
      ]} />
      {!!Object.keys(offer.factors).length && <Grid items={Object.entries(factors).map(([key, label]) => [label + " puanı", amountText(offer.factors[key])])} />}
      {!!offer.sources.length && (
        <div className="ix-scroll">
          <table className="ix-table">
            <thead><tr><th>Alan</th><th>Değer</th><th>Durum</th><th>Kaynak</th></tr></thead>
            <tbody>
              {Object.entries(offer.fields).map(([key, field]) => (
                <tr key={key}>
                  <th>{fields[key] ?? key}</th><td>{valueLabels[field.value ?? ""] ?? field.value ?? "—"}</td>
                  <td>{fieldStatus[field.status]}
                    {field.status === "human_reviewed" && offer.original_fields[key]?.value && (
                      <small> · İlk kayıt {offer.original_fields[key].value}</small>
                    )}
                  </td>
                  <td><a href={"#decision-source-" + field.message_id}>Kaynak kaydı</a></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {offer.review_reason && <p>Planlamacının inceleme gerekçesi · {offer.review_reason}</p>}
      {offer.sources.map((item) => (
        <div className="ix-inbox" key={item.id} id={"decision-source-" + item.id}>
          <b>Tedarikçi mesajı · {shortDate(item.created_at, true)}</b>
          <p>{item.body}</p>
          {item.mime === "image/png" && <a href={media(item.id)} target="_blank" rel="noreferrer">Teklif belgesini aç</a>}
          {item.mime === "audio/wav" && <audio src={media(item.id)} preload="none" controls />}
          {item.transcript && <p>{item.transcript}</p>}
        </div>
      ))}
    </>
  );
}

export function DecisionReview({
  offer, busy, onSubmit,
}: {
  offer: DecisionOffer; busy: boolean;
  onSubmit: (edits: Record<string, string>, reason: string) => void;
}) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const edits = Object.fromEntries(editable.flatMap((key) => {
      const value = String(form.get(key) ?? "").trim();
      return value ? [[key, value]] : [];
    }));
    onSubmit(edits, String(form.get("reason") ?? "").trim());
  }
  return (
    <form onSubmit={submit}>
      <h3>Kaynakla doğrula ve düzelt</h3>
      <p>Yalnızca kaynakta doğrulayabildiğiniz alanları değiştirin. Ondalıklar için nokta kullanın.</p>
      <details open={offer.status === "review"}>
        <summary>Alanları düzelt</summary>
        <div className="grid grid-cols-2 gap-2">
          {editable.map((key) => (
            <label key={key} className="grid min-w-0 gap-1 text-xs">
              <span>{fields[key]}</span>
              {key === "technical" ? (
                <select name={key} defaultValue="" className="rounded border px-2 py-1">
                  <option value="">Korunsun</option><option value="conforming">Uygun</option><option value="different">Uyumsuz</option>
                </select>
              ) : <input name={key} type={["delivery", "validUntil"].includes(key) ? "date" : "text"} autoComplete="off" className="rounded border px-2 py-1"
                placeholder={offer.fields[key]?.value ?? "Bilinmiyor"} maxLength={80} />}
            </label>
          ))}
        </div>
      </details>
      <label className="ix-inbox"><span>İnceleme gerekçesi</span><textarea name="reason" required minLength={8} maxLength={500} className="rounded border px-2 py-1" /></label>
      <label><input name="confirmed" type="checkbox" required /> Değişiklikleri teklif kaynağından doğruladım.</label>
      <div className="ix-actions"><Action type="submit" disabled={busy}>İncelemeyi kaydet</Action></div>
    </form>
  );
}

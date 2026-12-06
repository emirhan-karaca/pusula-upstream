"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { OpportunityScope, useIndustrial } from "../context";
import type { Profile, Quote, Workspace } from "../domain";
import { criteria, money, num, priorities, qty, shortDate } from "../format";
import { primaryMaterial, supplier } from "../selectors";
import { Action, Badge, Go, Grid, Modal, PageHead, Panel, WorkspaceScreen } from "../components/ui";
import { Evidence } from "../components/evidence";
import { DecisionWorkspace } from "../components/decision-workspace";
import { LiveMail } from "../components/live-mail";
import { LiveModelReview } from "../components/live-model-review";

function Order({ w, close }: { w: Workspace; close: () => void }) {
  const { mode, run, busy } = useIndustrial();
  const o = w.order;
  if (!o) return null;
  return (
    <Modal
      title={
        o.status === "draft"
          ? "Karar sizin. Kontrol edip onaylayın."
          : o.status === "ordered"
            ? "Sipariş onaylandı"
            : "Teslimat alındı"
      }
      label={"SİPARİŞ TASLAĞI · " + o.id}
      onClose={close}
      drawer
    >
      <Grid
        items={[
          ["Tedarikçi", supplier(w, o.supplierId)],
          ["Malzeme", primaryMaterial(w).name],
          ["Miktar", qty(o.quantity) + " adet"],
          ["Birim fiyat", money(o.unitPrice, 2)],
          ["Ara toplam", money(o.subtotal, 2)],
          ["Nakliye", money(o.freight, 2)],
          ["KDV %" + o.vatRate, money(o.tax, 2)],
          ["Genel toplam", money(o.total, 2)],
          ["Teslim", shortDate(o.deliveryDate, true) + " · " + w.rfq.destination],
          ["Ödeme", o.payment],
          ["Dayanak", o.reference],
        ]}
      />
      {o.status === "draft" ? (
        <>
          <p>
            {mode === "mock"
              ? "Onayınızla sipariş gönderimi simüle edilir."
              : "Onayınız bağlayıcı sipariş işlemini başlatır."}
          </p>
          <div className="ix-actions">
            <Action onClick={close}>Taslak olarak bırak</Action>
            <Action
              primary
              disabled={busy}
              onClick={() => void run({ type: "order", draftId: o.id, quoteId: o.quoteId })}
            >
              Onayla ve gönder
            </Action>
          </div>
        </>
      ) : (
        <>
          <div className="ix-notice">
            {o.status === "ordered"
              ? "Teslimat bekleniyor. Depo girişi henüz kaydedilmedi."
              : "Teslimat kaydı alındı."}
          </div>
          {mode === "mock" && <Go primary to="documents">İlk alımı kaydet</Go>}
          <Go to="inventory">Güncel stok tahmini</Go>
        </>
      )}
    </Modal>
  );
}
function Offers({ w }: { w: Workspace }) {
  const { run, busy, visit, flow } = useIndustrial();
  const [orderOpen, setOrderOpen] = useState(false),
    [all, setAll] = useState(false),
    [evidence, setEvidence] = useState<Quote | null>(null);
  const { decision: d, rfq } = w,
    ranked = d.ranking.map((r) => ({ r, q: w.quotes.find((q) => q.id === r.quoteId)! }));
  const rec = w.quotes.find((q) => q.id === d.recommendedId);
  useEffect(() => {
    if (d.ranking.length) visit("offers");
  }, [d.ranking.length, visit]);
  useEffect(() => {
    if (all || d.profile !== "urgent") visit("criteria");
  }, [all, d.profile, visit]);
  const uncertain = ranked.filter(({ r }) => r.upper > r.lower);
  const committed = w.order && w.order.status !== "draft";
  const draft = async (id: string) => {
    if (await run({ type: "draft", quoteId: id })) setOrderOpen(true);
  };
  const rows: [string, (q: Quote) => string][] = [
    ["Birim fiyat", (q) => money(q.price, 2)],
    ["Toplam maliyet · KDV hariç", (q) => money(q.net)],
    ["Nakliye", (q) => money(q.freight)],
    ["Mevcut stok", (q) => qty(q.available) + " adet"],
    ["Teslim", (q) => shortDate(q.deliveryDate)],
    ["Teklifteki termin", (q) => q.lead + (q.leadUnit === "business" ? " iş günü" : " takvim günü")],
    ["Minimum sipariş", (q) => qty(q.minimum)],
    ["Ödeme koşulları", (q) => q.payment],
    ["Teknik uyum", (q) => (q.technical ? "Uygun" : "Teyit bekliyor")],
    [
      rfq.requiredCertificate,
      (q) => (q.certified === null ? "Teyit bekliyor" : q.certified ? "Teyitli" : "Yok"),
    ],
    ["Kusur oranı", (q) => (q.defects === null ? "Bilinmiyor" : "%" + num(q.defects, 1))],
    ["İade", (q) => q.returns],
    ["Garanti", (q) => q.warranty],
    ["Zamanında teslim", (q) => (q.onTime === null ? "Bilinmiyor" : "%" + num(q.onTime))],
    ["Kaynak", (q) => q.reference],
  ];
  const tests: [string, (q: Quote) => boolean | null][] = [
    ["Teknik uyum", (q) => q.technical],
    ["En geç " + shortDate(rfq.deadline), (q) => q.deliveryDate <= rfq.deadline],
    [
      qty(rfq.quantity) + " adet tek seferde",
      (q) => q.available >= rfq.quantity && q.minimum <= rfq.quantity,
    ],
    [rfq.requiredCertificate, (q) => q.certified],
  ];
  return (
    <>
      <PageHead
        label={"AKILLI TEKLİF KARŞILAŞTIRMA · " + rfq.id}
        title="En düşük fiyat, en iyi karar değildir."
      />
      {rfq.status !== "completed" || !ranked.length ? (
        <Panel>
          <h2>Henüz karşılaştırılacak teklif yok</h2>
          <p>Görüşmeler tamamlanınca kesin koşulları karşılayan teklifler burada görünür.</p>
          <Go to="sourcing">Tedarik merkezine git</Go>
        </Panel>
      ) : (
        <>
          <div className="ix-between">
            <b>Satın alma önceliği</b>
            <div className="ix-chips">
              {Object.entries(priorities).map(([k, l]) => (
                <Action
                  key={k}
                  disabled={busy || !!committed}
                  aria-pressed={d.profile === k}
                  onClick={() => void run({ type: "priority", profile: k as Profile })}
                >
                  {l}
                </Action>
              ))}
            </div>
          </div>
          <Panel className="decision">
            <Badge tone={rec ? "blue" : "warning"}>{rec ? "Pusula’nın önerisi" : "Belirsizlik var"}</Badge>
            <h2>{rec ? supplier(w, rec.supplierId) : "Tercih için ek bilgi gerekiyor"}</h2>
            {rec ? (
              <>
                <p>
                  {priorities[d.profile]} profili için karar kaydında seçilen teklif.{" "}
                  {shortDate(rec.deliveryDate)} teslim, {rec.payment.toLocaleLowerCase("tr")}.
                </p>
                <Grid
                  items={[
                    ["Toplam maliyet", money(rec.net)],
                    ["Teslim", shortDate(rec.deliveryDate, true)],
                    ["Dayanak", rec.reference],
                  ]}
                />
              </>
            ) : (
              <p>
                Bilinmeyen kriterlerin puan aralıkları örtüşüyor. Eksik bilgiyi isteyebilir veya uygun
                tekliflerden birini seçebilirsiniz.
              </p>
            )}
            <div className="ix-actions">
              {w.order && (
                <Action primary onClick={() => setOrderOpen(true)}>
                  {committed ? "Onaylanan siparişi gör" : "Mevcut taslağı incele"}
                </Action>
              )}
              {rec && !w.order && (
                <Action primary disabled={busy} onClick={() => void draft(rec.id)}>
                  Sipariş taslağını incele
                </Action>
              )}
              {!flow && uncertain.map(({ q }) => (
                <Action
                  key={q.id}
                  disabled={busy || d.requestedInfo.includes(q.id) || !!committed}
                  onClick={() => void run({ type: "request-info", quoteId: q.id })}
                >
                  {d.requestedInfo.includes(q.id)
                    ? "Ek bilgi istendi"
                    : supplier(w, q.supplierId) + " · eksik bilgiyi iste"}
                </Action>
              ))}
            </div>
          </Panel>
          <Panel>
            <div className="ix-label">TERCİH KRİTERLERİ · AĞIRLIKLI PUAN</div>
            {ranked.map(({ q, r }) => (
              <div className="ix-score" key={q.id}>
                <div className="ix-between">
                  <b>{supplier(w, q.supplierId)}</b>
                  <code>
                    {num(r.lower, 1)}
                    {r.upper > r.lower ? "–" + num(r.upper, 1) : ""}
                  </code>
                </div>
                <div className="ix-segments">
                  {r.contributions.map(
                    (p, i) =>
                      p !== null && <i key={i} className={"criterion-" + i} style={{ width: p + "%" }} />,
                  )}
                  {r.upper > r.lower && <i className="unknown" style={{ width: r.upper - r.lower + "%" }} />}
                </div>
                <small>
                  {r.upper > r.lower ? "Performans geçmişi eksik" : "Tüm kriterlerin kaynağı var"}
                </small>
              </div>
            ))}
            <div className="ix-legend">
              {criteria.map((c, i) => (
                <span key={c}>
                  <i className={"criterion-" + i} />
                  {c} · {d.weights[i]}
                </span>
              ))}
            </div>
          </Panel>
          <Panel>
            <div className="ix-label">KESİN GEREKSİNİMLER</div>
            <div className="ix-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Koşul</th>
                    {w.quotes.map((q) => (
                      <th key={q.id}>{supplier(w, q.supplierId)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {tests.map(([l, f]) => (
                    <tr key={l}>
                      <th>{l}</th>
                      {w.quotes.map((q) => (
                        <td key={q.id}>
                          <Badge tone={f(q) === true ? "green" : f(q) === false ? "red" : "warning"}>
                            {f(q) === true ? "✓" : f(q) === false ? "✕" : "?"}
                          </Badge>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {w.quotes
              .filter((q) => !ranked.some((x) => x.q.id === q.id))
              .map((q) => (
                <p key={q.id}>
                  <b>{supplier(w, q.supplierId)}</b> ·{" "}
                  {tests
                    .filter(([, f]) => f(q) !== true)
                    .map(([label]) => label)
                    .join(", ")}{" "}
                  için koşul karşılanmadı veya kanıt eksik.
                </p>
              ))}
          </Panel>
          <Panel>
            <div className="ix-between">
              <div className="ix-label">TEKLİF AYRINTILARI VE SEÇİM</div>
              <Action onClick={() => setAll(!all)}>
                {all ? "Kriterleri daralt" : "Tüm kriterleri göster"}
              </Action>
            </div>
            <div className="ix-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Kriter</th>
                    {ranked.map(({ q }) => (
                      <th key={q.id}>{supplier(w, q.supplierId)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(0, all ? undefined : 5).map(([l, f]) => (
                    <tr key={l}>
                      <th>{l}</th>
                      {ranked.map(({ q }) => (
                        <td key={q.id}>{f(q)}</td>
                      ))}
                    </tr>
                  ))}
                  <tr>
                    <th>Dayanak</th>
                    {ranked.map(({ q }) => (
                      <td key={q.id}>
                        <Action onClick={() => setEvidence(q)}>Kaynağı aç</Action>
                      </td>
                    ))}
                  </tr>
                  <tr>
                    <th>Kararınız</th>
                    {ranked.map(({ q }) => (
                      <td key={q.id}>
                        <Action
                          aria-label={supplier(w, q.supplierId) + " teklifini seç"}
                          disabled={busy || !!committed}
                          onClick={() => void draft(q.id)}
                        >
                          Bu teklifi seç
                        </Action>
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          </Panel>
        </>
      )}
      {orderOpen && w.order && <Order w={w} close={() => setOrderOpen(false)} />}
      {evidence && <Evidence w={w} q={evidence} onClose={() => setEvidence(null)} />}
    </>
  );
}
function SelectedOffers() {
  const query = useSearchParams();
  const campaign = query.get("campaign");
  const offer = query.get("offer");
  return (
    <OpportunityScope enabled={query.get("flow") === "opportunity"}>
    <WorkspaceScreen>
      {(w) =>
        w.foundation?.dataset === "live" ? (
          <><PageHead label="CANLI TEKLİFLER" title="Tedarikçilerin bildirdiği koşullar" />
            <LiveMail key={campaign ?? w.rfq.id} w={w} campaign={campaign ?? undefined} offerView />
            <LiveModelReview /></>
        ) : w.foundation ? (
          <DecisionWorkspace key={(campaign || w.rfq.id) + ":" + (offer ?? "")} campaign={campaign || w.rfq.id} focusOffer={offer ?? undefined} />
        ) : (
          <Offers key={w.rfq.id} w={w} />
        )
      }
    </WorkspaceScreen>
    </OpportunityScope>
  );
}

export function OffersScreen() {
  return <Suspense fallback={<Panel><p role="status">Teklifler yükleniyor…</p></Panel>}><SelectedOffers /></Suspense>;
}

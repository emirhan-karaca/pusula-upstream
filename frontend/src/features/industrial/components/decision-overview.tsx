"use client";

import { factors, type Decision, type DecisionOffer } from "../decision-api";
import { shortDate } from "../format";
import { amountText, quantityText, tryText } from "./decision-evidence";
import { Action, Badge, Panel } from "./ui";

const factorColors: Record<string, string> = {
  price: "#17181b", delivery: "#2858dc", quality: "#7298e5", reliability: "#298b93", payment: "#a4a6ae",
};

export function RecommendationCard({ view, offer, evidence, preview }: {
  view: Decision; offer: DecisionOffer; evidence: () => void; preview?: () => void;
}) {
  const history = offer.history;
  const difference = view.cost_difference;
  const buffer = view.delivery_buffer_days;
  const deliver = offer.fields.delivery?.value;
  const costs = difference && view.comparison ? difference === "0.00"
    ? "Genel toplamı " + view.comparison + " ile aynı."
    : view.comparison + " teklifine göre " + tryText(difference.replace(/^-/, "")) + (difference.startsWith("-") ? " daha düşük." : " daha yüksek.") : null;
  const facts = [
    deliver ? "Teslim " + shortDate(deliver) + (view.depletion_date ? " · tükenme tahmini " + shortDate(view.depletion_date) : "") : null,
    buffer != null ? buffer >= 0 ? buffer + " gün teslimat tamponu" : Math.abs(buffer) + " gün tahmini stok açığı" : null,
    history?.on_time_percent != null ? "Zamanında teslim %" + amountText(history.on_time_percent) + " · " + history.orders + " sipariş" : null,
    history?.defect_percent != null ? "Kusur oranı %" + amountText(history.defect_percent) : null,
    offer.payment_days != null ? amountText(offer.payment_days, 0) + " gün vade · %" + amountText(offer.deposit_percent) + " peşinat" : null,
    "Toplam edinim maliyeti " + tryText(offer.amounts?.total) + " · KDV dahil",
  ].filter((fact): fact is string => !!fact);
  return <section className="ix-hero ix-recommendation">
    <div className="hero-body">
      <div className="ix-actions"><i className="ix-orb" aria-hidden="true" /><b>Pusula’nın önerisi</b>
        {view.provisional && <Badge tone="warning">Belirsizlik var</Badge>}
      </div>
      <h2>{offer.supplier}</h2>
      <p>Seçtiğiniz öncelik için en yüksek güvenli puan alt sınırına sahip teklif. {costs}
        {view.provisional && " Eksik veya örtüşen performans kanıtları nedeniyle kararınızı bekliyorum."}</p>
      <ul className="ix-evidence-grid">{facts.map(fact => <li key={fact}><span aria-hidden="true">✓</span>{fact}</li>)}</ul>
      <div className="ix-label">KAYNAK · {offer.sources.length} görüşme kaydı{history ? " · " + history.source + " performans kaydı" : ""}</div>
    </div>
    <footer>
      {preview && <Action className="ix-ink" onClick={preview}>Satın alma taslağını incele</Action>}
      <Action onClick={evidence}>Önerinin dayanağını aç</Action>
    </footer>
  </section>;
}

export function RequirementsAndScores({ view, ranked, open }: {
  view: Decision; ranked: DecisionOffer[]; open: (offer: DecisionOffer) => void;
}) {
  const matrix = [...ranked, ...view.offers.filter(offer => offer.status !== "eligible" && offer.source_message)];
  const requirements = [
    ["technical", "Teknik uyum · " + view.sku], ["delivery", "Teslim en geç " + shortDate(view.deadline)],
    ["stock", quantityText(view.quantity) + " " + view.unit + " tek seferde"], ["certificate", view.certificate || "Belge gereksinimi"],
  ] as const;
  return <div className="ix-split ix-operation-split">
    <Panel>
      <div className="ix-label section-label">TERCİH KRİTERLERİ · AĞIRLIKLI PUAN</div>
      <div className="ix-score-list">{ranked.map(offer => {
        const score = offer.score_lower === offer.score_upper ? amountText(offer.score_lower) :
          amountText(offer.score_lower) + "–" + amountText(offer.score_upper);
        const unknown = Object.entries(factors).filter(([key]) => offer.factors[key] === null)
          .map(([key, name]) => ({ name, weight: view.weights[key] }));
        return <button className={"ix-score" + (offer.id === view.recommended ? " selected" : "")} key={offer.id} onClick={() => open(offer)}>
          <div className="ix-between"><b>{offer.supplier}</b><code>{score}</code></div>
          <div className="ix-score-meter" aria-hidden="true">
            {Object.entries(offer.contributions).map(([key, points]) => <i key={key} style={{ width: points + "%", background: factorColors[key] }} />)}
            {unknown.map(({ name, weight }) => <i className="unknown" key={name} style={{ width: weight + "%" }} />)}
          </div>
          <small>{unknown.length > 0 ? "Bilinmiyor · " + unknown.map(item => item.name).join(", ") : "Tüm tercih kriterleri kaynaklı"}</small>
        </button>;
      })}</div>
      <div className="ix-score-legend">{Object.entries(factors).map(([key, name]) => <small key={key}><i style={{ background: factorColors[key] }} />{name} %{view.weights[key]}</small>)}</div>
    </Panel>
    <Panel>
      <div className="ix-label section-label">KESİN GEREKSİNİMLER</div>
      <div className="ix-scroll">
        <table className="ix-decision-matrix" aria-label="Kesin gereksinimler matrisi">
          <thead><tr><th scope="col">Gereksinim</th>{matrix.map(offer => <th scope="col" key={offer.id}>{offer.supplier}</th>)}</tr></thead>
          <tbody>{requirements.map(([key, name]) => <tr key={key}><th scope="row">{name}</th>
            {matrix.map(offer => {
              const result = offer.requirements[key];
              const meaning = result === true ? "Uygun" : result === false ? "Uyumsuz" : "Bilinmiyor";
              return <td key={offer.id}><span className={"event-mark " + (result === true ? "done" : result === false ? "reject" : "need")}
                role="img" aria-label={meaning} title={meaning}>{result === true ? "✓" : result === false ? "×" : "?"}</span></td>;
            })}
          </tr>)}</tbody>
        </table>
      </div>
    </Panel>
  </div>;
}

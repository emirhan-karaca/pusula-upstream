"use client";

import { useEffect, useRef, useState } from "react";
import { useIndustrial } from "../context";
import { subscribeCampaign } from "../campaign-events";
import { campaignPath, factors, getDecision, profiles, saveDecision, strategies, type Decision, type DecisionOffer, type DecisionProfile } from "../decision-api";
import { shortDate } from "../format";
import { amountText, DecisionEvidence, DecisionReview, Finance, quantityText, reasonText, tryText } from "./decision-evidence";
import { OutreachRecords } from "./outreach-records";
import { RecommendationCard, RequirementsAndScores } from "./decision-overview";
import { Action, Badge, Go, Grid, Modal, PageHead, Panel } from "./ui";

type Dialog = { kind: "evidence" | "approval" | "draft"; offer: DecisionOffer };
type Loaded = { key: string; decision?: Decision; error?: string };

const readable = (e: unknown) => e instanceof Error && e.name !== "ZodError" ? e.message : "Karar verisi okunamadı.";
const listed = (keys: string[]) => keys.map(reasonText).join(" · ");
const score = (offer: DecisionOffer) => offer.score_lower === offer.score_upper
  ? amountText(offer.score_lower) : amountText(offer.score_lower) + "–" + amountText(offer.score_upper);
const delivery = (o: DecisionOffer) => o.lead_days == null || !o.fields.delivery?.value
  ? "—" : shortDate(o.fields.delivery.value) + " · " + o.lead_days + " takvim günü";

function RankedOffers({ offers, view, onOpen }: { offers: DecisionOffer[]; view: Decision; onOpen: (dialog: Dialog) => void }) {
  return (
    <Panel>
      <h2>Sıralanan teklifler</h2>
      <div className="ix-scroll">
        <table className="ix-table" aria-label="Uygun teklif sıralaması">
          <thead><tr>
            <th scope="col">Tedarikçi</th><th scope="col">Puan</th><th scope="col">Genel toplam</th>
            <th scope="col">Teslim</th><th scope="col">Kusur / zamanında teslim</th><th scope="col">Vade / peşinat</th><th scope="col">Karar</th>
          </tr></thead>
          <tbody>
            {offers.map((offer, index) => (
              <tr key={offer.id}>
                <th scope="row">{index + 1}. {offer.supplier}</th><td>{score(offer)}</td>
                <td>{tryText(offer.amounts?.total)}</td><td>{delivery(offer)}</td>
                <td>{offer.history?.defect_percent == null ? "—" : "%" + amountText(offer.history.defect_percent)} / {offer.history?.on_time_percent == null ? "—" : "%" + amountText(offer.history.on_time_percent)}</td>
                <td>{offer.payment_days == null ? "—" : amountText(offer.payment_days, 0) + " gün"} / {offer.deposit_percent == null ? "—" : "%" + amountText(offer.deposit_percent)}</td>
                <td><div className="ix-actions">
                  <Action onClick={() => onOpen({ kind: "evidence", offer })} aria-label={offer.supplier + " dayanağını incele"}>Dayanak</Action>
                  {view.can_manage && view.status === "ready_for_evaluation" && !view.draft && (
                    <Action onClick={() => onOpen({ kind: "approval", offer })} aria-label={offer.supplier + " teklifini seç"}>Teklifi seç</Action>
                  )}
                </div></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details>
        <summary>Puan nasıl hesaplanıyor?</summary>
        <ul>
          <li>Fiyat puanı, uygun en düşük genel toplamın teklif toplamına oranıdır.</li>
          <li>Teslimat puanı, en kısa süre + 1 günün teklif süresi + 1 güne oranıdır.</li>
          <li>Kalite puanı 100 eksi kusur oranı, güvenilirlik puanı zamanında teslimat yüzdesidir.</li>
          <li>Ödeme puanında vade 90 günle sınırlanır ve vade avantajı peşin ödenmeyen paya uygulanır.</li>
          <li>Kriter puanları strateji ağırlıklarıyla toplanır. Geçmişi bilinmeyen kriterlerin olası katkısı puan aralığında gösterilir. Sıralama aralığın alt sınırına dayanır.</li>
        </ul>
      </details>
    </Panel>
  );
}

export function DecisionWorkspace({ campaign, focusOffer }: { campaign: string; focusOffer?: string }) {
  const { apiBase, refresh } = useIndustrial();
  const [profile, setProfile] = useState<DecisionProfile>("urgent");
  const [reload, setReload] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [opened, setDialog] = useState<Dialog | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState("");
  const [notice, setNotice] = useState("");
  const attempt = useRef<{ body: string; key: string } | null>(null);
  const requestKey = [campaign, profile, reload].join(":");
  const view = loaded?.key === requestKey ? loaded.decision : undefined;
  const cursor = view?.cursor;

  useEffect(() => {
    const controller = new AbortController();
    getDecision(campaign, profile, apiBase, controller.signal)
      .then((decision) => { if (!controller.signal.aborted) setLoaded({ key: requestKey, decision }); })
      .catch((e: unknown) => { if (!controller.signal.aborted) setLoaded({ key: requestKey, error: readable(e) }); });
    return () => controller.abort();
  }, [campaign, profile, apiBase, requestKey]);

  useEffect(() => {
    if (cursor === undefined) return;
    return subscribeCampaign(campaignPath(campaign), cursor, apiBase, async (signal) => {
      const decision = await getDecision(campaign, profile, apiBase, signal);
      if (!signal.aborted) setLoaded({ key: requestKey, decision });
    }, () => {});
  }, [apiBase, campaign, cursor, profile, requestKey]);

  function open(next: Dialog) {
    setProblem("");
    setDialog(next);
  }

  async function save(offer: DecisionOffer, review?: { edits: Record<string, string>; reason: string }) {
    if (!view || saving) return;
    const body = JSON.stringify([campaign, view.token, offer.id, review]);
    if (attempt.current?.body !== body) attempt.current = { body, key: crypto.randomUUID() };
    setProblem("");
    setNotice("");
    setSaving(true);
    try {
      const result = await saveDecision(campaign, view, offer, attempt.current.key, review, apiBase);
      setLoaded({ key: requestKey, decision: result });
      setDialog(null);
      setDismissed(true);
      setNotice(review ? "İnceleme kaydedildi; teklifler yeniden değerlendirildi." : "Satın alma taslağı kaydedildi.");
      attempt.current = null;
      void refresh();
    } catch (error) {
      setProblem(readable(error));
    } finally {
      setSaving(false);
    }
  }

  const offers = new Map(view?.offers.map((offer) => [offer.id, offer]));
  const ranked = view?.ranked.flatMap((id) => { const offer = offers.get(id); return offer ? [offer] : []; }) ?? [];
  const recommendation = view?.recommended ? offers.get(view.recommended) : undefined;
  const draft = view?.draft;
  const unranked = view?.offers.filter((offer) => offer.status !== "eligible") ?? [];
  const direct = focusOffer && !dismissed ? offers.get(focusOffer) : undefined;
  const dialog = opened ?? (direct ? { kind: "evidence" as const, offer: direct } : null);
  const selected = dialog?.kind === "draft" ? dialog.offer : dialog ? offers.get(dialog.offer.id) : undefined;
  return (
    <>
      <PageHead label={"AKILLI TEKLİF KARŞILAŞTIRMA · " + campaign} title="En düşük fiyat, en iyi karar değildir." />
      <div className="ix-strategies">
        <b>Satın alma önceliği</b>
        <div className="ix-chips">
          {profiles.map((key) => <Action key={key} aria-pressed={profile === key} disabled={saving} onClick={() => { setDialog(null); setDismissed(true); setProfile(key); }}>{strategies[key]}</Action>)}
        </div>
      </div>
      {!view && <Panel>
        {loaded?.key === requestKey && loaded.error ? <>
          <p role="alert">{loaded.error}</p><Action onClick={() => setReload((value) => value + 1)}>Yenile</Action>
        </> : <p role="status">Karar verileri yükleniyor…</p>}
      </Panel>}
      {notice && <div className="ix-notice" role="status">{notice}</div>}
      {view && <>
        {draft && <Panel className="decision">
          <Badge tone="blue">Satın alma taslağı</Badge>
          <h2>{draft.selected.supplier}</h2>
          <p>{shortDate(draft.created_at, true)} · {strategies[draft.profile]} · {tryText(draft.total)}</p>
          <Action onClick={() => open({ kind: "draft", offer: draft.selected })}>Kaydedilen taslağı incele</Action>
        </Panel>}
        {recommendation ? <RecommendationCard view={view} offer={recommendation}
          evidence={() => open({ kind: "evidence", offer: recommendation })}
          preview={view.can_manage && view.status === "ready_for_evaluation" && !draft ? () => open({ kind: "approval", offer: recommendation }) : undefined}
        /> : <Panel className="decision">
          <Badge tone="warning">Sıralama bekleniyor</Badge>
          <h2>Karşılaştırılabilir teklif yok</h2>
          <p>Teknik uygunluk, miktar, teslim tarihi ve fiyat koşulları doğrulanan teklifler sıralamaya girer.</p>
          <Grid items={[
            ["Teknik gereksinim", view.sku + " · " + view.specification],
            ["Kampanya miktarı", quantityText(view.quantity) + " " + view.unit],
            ["Son teslim tarihi", shortDate(view.deadline, true)],
            ["Strateji ağırlıkları", Object.entries(factors).map(([key, label]) => label + " %" + view.weights[key]).join(" · ")],
          ]} />
          <Go to="sourcing">Tedarik merkezine git</Go>
        </Panel>}
        {!!ranked.length && <RequirementsAndScores view={view} ranked={ranked} open={offer => open({ kind: "evidence", offer })} />}
        {!!ranked.length && <RankedOffers offers={ranked} view={view} onOpen={open} />}
        {!!unranked.length && <Panel>
          <h2>İnceleme bekleyen ve elenen teklifler</h2>
          <div className="ix-scroll">
            <table className="ix-table" aria-label="Sıralama dışındaki teklifler">
              <thead><tr><th scope="col">Tedarikçi</th><th scope="col">Durum</th><th scope="col">Gerekçe</th><th scope="col">Dayanak</th></tr></thead>
              <tbody>{unranked.map((offer) => (
                <tr key={offer.id}>
                  <th scope="row">{offer.supplier}</th>
                  <td><Badge tone="warning">{offer.status === "excluded" ? "Elendi" : "İnceleme bekliyor"}</Badge></td>
                  <td>{listed(offer.status === "excluded" ? offer.excluded : offer.unresolved)}</td>
                  <td>{offer.source_message && <Action onClick={() => open({ kind: "evidence", offer })}>İncele</Action>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </Panel>}
        <Panel><OutreachRecords campaign={campaign} cursor={view.cursor} view="quotes" /></Panel>
        {dialog && selected && <Modal label={dialog.kind === "draft" ? "SATIN ALMA TASLAĞI" : "TEKLİF DAYANAĞI"}
          title={selected.supplier} onClose={() => { if (!saving) { setDialog(null); setDismissed(true); } }} drawer>
          {problem && <p role="alert">{problem} <Action onClick={() => { setDialog(null); setDismissed(true); setReload((value) => value + 1); }}>Teklifleri yenile</Action></p>}
          {dialog.kind === "approval" ? <>
            <p>{strategies[view.profile]} · {delivery(selected)}. Onayınız, bu teklif için şirket içinde bir satın alma taslağı oluşturur.</p>
            <Finance offer={selected} />
            <Action primary disabled={saving || selected.status !== "eligible" || !!view.draft} onClick={() => void save(selected)}>Onayla ve taslak oluştur</Action>
          </> : <>
            <DecisionEvidence offer={selected} campaign={campaign} base={apiBase} />
            {dialog.kind === "evidence" && view.can_manage && view.status === "ready_for_evaluation" && !view.draft && selected.review_allowed && (
              <DecisionReview offer={selected} busy={saving} onSubmit={(edits, reason) => void save(selected, { edits, reason })} />
            )}
          </>}
        </Modal>}
      </>}
    </>
  );
}

"use client";
import Link from "next/link";
import { campaignCounts, unresolvedInterventions, useCampaignAgent } from "../campaign-agent";
import type { Workspace } from "../domain";
import { shortDate } from "../format";
import { href, opportunityHref, screenFor } from "../navigation";
import { primaryMaterial, supplier } from "../selectors";
import { Authorize } from "./authorization";
import { CampaignApproval, approvalStep } from "./campaign-approval";
import { handoffReasons } from "./outreach-records";
import { Go, PageHead, Panel, WorkspaceScreen } from "./ui";

export function ExpertFeed({ w, rail = false }: { w: Workspace; rail?: boolean }) {
  return w.foundation ? <AgentFeed w={w} rail={rail} /> : <DemoFeed w={w} rail={rail} />;
}

function AgentFeed({ w, rail }: { w: Workspace; rail: boolean }) {
  const { value, error, reload } = useCampaignAgent();
  const live = w.foundation?.dataset === "live";
  const pending = unresolvedInterventions(value);
  const approval = approvalStep(value);
  const { ready } = campaignCounts(value);
  const reviewOffers = value?.campaign.status === "ready_for_evaluation" && ready > 0;
  const records = w.activity.filter(event => event.kind !== "done");
  const completed = w.activity.filter(event => event.kind === "done");
  const critical = w.foundation?.recommendations.find(record => record.level === "critical");
  const count = pending.length + Number(!!approval) + Number(!!reviewOffers);
  function list(items: typeof records, empty: string) {
    if (!items.length) return <small>{empty}</small>;
    return items.slice(0, rail ? 5 : undefined).map(event => <Link className="ix-event" key={event.id} href={href(screenFor(event.screen))}>
      <span className={"event-mark " + event.kind}>{event.kind === "done" ? "✓" : event.kind === "need" ? "!" : "·"}</span>
      <div><p>{event.text}</p><time>{event.occurredAt ? shortDate(event.occurredAt) + " · " : ""}{event.time}</time></div>
    </Link>);
  }
  return <div className="ix-feed">
    <div className="ix-label">{live ? "ONAY GEREKTİREN GÖRÜŞMELER" : "ONAYINIZI BEKLEYEN · " + count}</div>
    {!value && error && <p role="alert">{error} <button className="ix-text-button" onClick={reload}>Yenile</button></p>}
    {live ? <small>Canlı görüşmeleri <Link href={href("sourcing")}>Tedarik arama</Link> ekranında inceleyin.</small>
      : !count && <small>{value ? "Bekleyen karar yok." : "Kararlar yükleniyor…"}</small>}
    {approval && <div className="ix-inbox"><span>{approval === "contact" ? "Alternatif tedarikçiler belirlendi. Görüşme kapsamı onayınızı bekliyor." :
      approval === "start" ? "Onaylanan kampanya görevi başlatılmayı bekliyor." : "Alternatif tedarikçileri incelemek için keşif onayınızı bekliyorum."}</span>
      <CampaignApproval label="İncele" /></div>}
    {pending.map(thread => <div className="ix-inbox" key={thread.id}>
      <span>{thread.name} · {handoffReasons[thread.review?.reason ?? ""] ?? "İnsan incelemesi gerekiyor"}</span>
      <Link className="ix-button primary" href={href("sourcing") + "?thread=" + encodeURIComponent(thread.id)}>İncele</Link>
    </div>)}
    {reviewOffers && <div className="ix-inbox"><span>{ready} teklif incelemenizi bekliyor.</span>
      <Link className="ix-button primary" href={href("offers") + "?campaign=" + encodeURIComponent(value.campaign.id)}>Karşılaştır</Link></div>}
    <div className="ix-label feed-label">FAALİYET</div>
    {critical && <Link className="ix-event" href={href("inventory") + "?material=" + encodeURIComponent(critical.materialId)}>
      <span className="event-mark need">!</span><div><p>{critical.reason}</p><time>Stok analizi →</time></div>
    </Link>}
    {list(records, "Henüz kaydedilmiş kampanya faaliyeti yok.")}
    <div className="ix-label feed-label">TAMAMLANAN İŞLER</div>
    {list(completed, "Henüz tamamlanmış iş yok.")}
  </div>;
}

function DemoFeed({ w, rail = false }: { w: Workspace; rail?: boolean }) {
  const needs = w.rfq.conversations.filter((c) => c.status === "human" && !c.handoff);
  const opportunityNeeds = w.opportunity?.rfq.conversations.filter((c) => c.status === "human" && !c.handoff) ?? [];
  const risk = w.risks.find((r) => r.severity === "warning" && !r.resolution);
  const offers =
    w.decision.ranking.length > 0 && w.order?.status !== "ordered" && w.order?.status !== "received";
  const awaiting = w.rfq.status === "awaiting_approval";
  const count = Number(awaiting) + Number(!!risk) + Number(offers) + needs.length + opportunityNeeds.length;
  return (
    <div className="ix-feed">
      <div className="ix-label">ONAYINIZI BEKLEYEN · {count}</div>
      {count === 0 && <small>Bekleyen karar yok.</small>}
      {awaiting && (
        <div className="ix-inbox">
          <span>
            {primaryMaterial(w).category} için {w.rfq.candidates.length} tedarikçiyle ön görüşme başlatmak
            istiyorum.
          </span>
          <Authorize w={w} label="Onayla" primary={false} />
        </div>
      )}
      {needs.map((c) => (
        <div className="ix-inbox" key={c.supplierId}>
          <span>{supplier(w, c.supplierId)} · kararınız gerekiyor.</span>
          <Link
            className="ix-button"
            href={href("sourcing") + "?supplier=" + encodeURIComponent(c.supplierId)}
          >
            İncele
          </Link>
        </div>
      ))}
      {opportunityNeeds.map((c) => (
        <div className="ix-inbox" key={"opportunity-" + c.supplierId}>
          <span>Alım fırsatı · {supplier(w, c.supplierId)} · kararınız gerekiyor.</span>
          <Link className="ix-button" href={opportunityHref("sourcing") + "&supplier=" + encodeURIComponent(c.supplierId)}>İncele</Link>
        </div>
      ))}
      {offers && (
        <div className="ix-inbox">
          <span>{w.decision.ranking.length} teklif incelemenizi bekliyor.</span>
          <Go to="offers">Karşılaştır</Go>
        </div>
      )}
      {risk && (
        <div className="ix-inbox">
          <span>
            {risk.kind} · {risk.title.split(" · ")[0]}.
          </span>
          <Go to="risk">Kontrol et</Go>
        </div>
      )}
      <div className="ix-label feed-label">FAALİYET</div>
      {w.activity.length === 0 && <small>Henüz kaydedilmiş bir işlem yok.</small>}
      {w.activity.slice(0, rail ? 8 : undefined).map((e) => (
        <Link className="ix-event" key={e.id} href={href(screenFor(e.screen))}>
          <span className={"event-mark " + e.kind}>
            {e.kind === "done" ? "✓" : e.kind === "need" ? "!" : "·"}
          </span>
          <div>
            <p>{e.text}</p>
            <time>{e.time}</time>
          </div>
        </Link>
      ))}
    </div>
  );
}
export function ExpertScreen() {
  return (
    <WorkspaceScreen>
      {(w) => (
        <>
          <PageHead label="UZMAN MASASI" title="Pusula’nın sizin için yaptıkları." />
          <Panel>
            <ExpertFeed w={w} />
          </Panel>
        </>
      )}
    </WorkspaceScreen>
  );
}

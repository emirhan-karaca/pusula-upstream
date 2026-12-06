"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { read } from "../api";
import { campaignCounts, campaignSchema, campaignStates, lastReply, threadIsActive, useCampaignAgent, type Operations } from "../campaign-agent";
import { useIndustrial } from "../context";
import { campaignPath } from "../decision-api";
import type { Workspace } from "../domain";
import { qty, shortDate } from "../format";
import { messageSummary } from "../message-presentation";
import { href } from "../navigation";
import { CampaignApproval, CampaignScope, approvalStep } from "./campaign-approval";
import { reasonText } from "./decision-evidence";
import { handoffReasons, Messages, threadStatus, type Thread } from "./outreach-records";
import { Action, Badge, Go, Modal, Panel } from "./ui";

const filters = ["Tümü", "Kısa liste", "Kararınız gerekli", "Elenen", "Bekleyen"] as const;
type Filter = (typeof filters)[number];

function group(thread: Thread, value: Operations): Filter {
  const offer = value.decision.offers.find(o => o.id === thread.id);
  if (offer?.status === "eligible") return "Kısa liste";
  if (offer?.status === "excluded" || ["cancelled", "failed", "not_eligible"].includes(thread.status) ||
    thread.review?.resolution === "closed") return "Elenen";
  if (thread.review || thread.status === "human_review_required") return "Kararınız gerekli";
  return "Bekleyen";
}

function label(thread: Thread, filter: Filter) {
  if (thread.review?.resolution === "taken_over") return "Size devredildi";
  if (thread.review?.resolution === "closed") return "İnceleme kapatıldı";
  if (filter === "Kısa liste") return filter;
  if (filter === "Elenen") return "Elendi";
  return threadStatus[thread.status] ?? "İnceleme gerekli";
}

function interventionText(thread: Thread) {
  return thread.review?.reason ? handoffReasons[thread.review.reason] ?? "Uzman incelemesi gerekiyor" : "";
}

function Funnel({ value }: { value: Operations }) {
  const counts = campaignCounts(value);
  const reduced = useReducedMotion();
  const steps = [
    ["Tedarikçi keşfi", counts.discovered], ["Sizin seçtiğiniz", counts.selected], ["İletişim başlatıldı", counts.sent], ["Yanıt alındı", counts.answered],
    ["Stok teyit edildi", counts.stock], ["Teknik uyum", counts.technical], ["Ticari koşullar tamam", counts.commercial],
    ["Teslimat şartı uygun", counts.delivery], ["Kısa liste", counts.ready],
  ] as const;
  const universe = Math.max(counts.discovered, counts.selected, 1);
  return <div className="ix-live-funnel" aria-label="Kampanya aşamaları">
    {steps.map(([name, count], i) => <div key={name}>
      <small>{name}</small>
      <div className="ix-live-track" aria-hidden="true"><motion.i initial={reduced ? false : { width: 0 }}
        animate={{ width: (100 * count) / universe + "%" }}
        transition={reduced ? { duration: 0 } : { type: "spring", stiffness: 52, damping: 18, mass: 0.8 }}
        className={i === 8 ? "blue" : i >= 6 ? "ink" : ""} /></div>
      <motion.b key={count} initial={reduced ? false : { opacity: 0.4, y: 3 }} animate={{ opacity: 1, y: 0 }}
        transition={{ duration: reduced ? 0 : 0.25 }}>{count}</motion.b>
    </div>)}
  </div>;
}

function StageFlow({ value }: { value: Operations }) {
  const counts = campaignCounts(value);
  const stages = [
    ["Bulundu", counts.discovered, "Dizinden eşleşen firmalar"],
    ["Siz seçtiniz", counts.selected, "Görüşme izni verilenler"],
    ["Yanıt verdi", counts.answered, "Teklif bilgisi gönderenler"],
    ["Kısa listede", counts.ready, "Karşılaştırmaya hazır"],
  ] as const;
  return <div className="ix-stage-flow" aria-label="Tedarikçi seçim özeti">
    {stages.map(([name, count, note]) => <div key={name}>
      <b>{count}</b><span>{name}</span><small>{note}</small>
    </div>)}
  </div>;
}

function ReviewActions({ thread }: { thread: Thread }) {
  const { value, resolve, busy } = useCampaignAgent();
  if (!thread.review || thread.review.resolution || !value?.campaign.canManage) return null;
  const reason = thread.review.reason;
  return <div className="ix-actions">
    <Action className="ix-ink" disabled={busy} onClick={() => void resolve(thread.id, "taken_over")}>Görüşmeyi bana devret</Action>
    <Action disabled={busy} onClick={() => void resolve(thread.id, "closed")}>
      {reason === "nda" ? "NDA olmadan devam etme" : reason === "commitment" ? "Taahhüt vermeyeceğiz, kapat" : "İncelemeyi kapat"}
    </Action>
    {["critical_info_missing", "model_review", "technical_uncertainty", "currency_review", "financial_conflict"].includes(reason) &&
      value.campaign.status === "ready_for_evaluation" &&
      <Link className="ix-button" href={href("offers") + "?campaign=" + encodeURIComponent(value.campaign.id) + "&offer=" + thread.id}>Teklifi incele</Link>}
  </div>;
}

export function ConversationDrawer({ value, thread, close }: { value: Operations; thread: Thread; close: () => void }) {
  const { apiBase } = useIndustrial();
  const offer = value.decision.offers.find(offer => offer.id === thread.id);
  const missing = offer?.unresolved.filter(code => code !== "source_missing") ?? [];
  return <Modal title={thread.name} label="TEDARİKÇİ GÖRÜŞMESİ" onClose={close} drawer>
    <Badge tone={group(thread, value) === "Elenen" ? "red" : "blue"}>{label(thread, group(thread, value))}</Badge>
    {thread.review && <div className="ix-notice warning">
      <b>{interventionText(thread)}</b><p>{thread.review.action}</p>
    </div>}
    {!!offer?.excluded.length && <div className="ix-notice"><b>Elenme gerekçesi</b><p>{offer.excluded.map(reasonText).join(" · ")}</p></div>}
    {missing.length > 0 && <div className="ix-notice"><b>Doğrulanması gereken bilgiler</b><p>{missing.map(reasonText).join(" · ")}</p></div>}
    <ReviewActions thread={thread} />
    <div className="ix-label">GÖRÜŞME GEÇMİŞİ</div>
    {thread.messages.length ? <Messages rows={thread.messages} path={campaignPath(value.campaign.id)} base={apiBase} /> : <p>Henüz kayıtlı mesaj yok.</p>}
  </Modal>;
}

export function CampaignControl({ w }: { w: Workspace }) {
  const { apiBase } = useIndustrial();
  const { id, value, busy, error, choose, reload, command } = useCampaignAgent();
  const router = useRouter();
  const queryThread = useSearchParams().get("thread");
  const [campaigns, setCampaigns] = useState<string[]>([]);
  const [opened, setOpened] = useState<string>();
  const [secondary, setSecondary] = useState<"cancel" | "revoke" | null>(null);
  const [filter, setFilter] = useState<Filter>("Tümü");
  useEffect(() => {
    const controller = new AbortController();
    void read("/api/v2/industrial/campaigns", { signal: controller.signal }, apiBase)
      .then(response => { if (!controller.signal.aborted) setCampaigns(campaignSchema.array().parse(response).map(row => row.id)); })
      .catch(() => {});
    return () => controller.abort();
  }, [apiBase, w.rfq.id]);
  if (!value) return <Panel>{error ? <p role="alert">{error} <Action onClick={reload}>Yeniden dene</Action></p> : <p role="status">Kampanya yükleniyor…</p>}</Panel>;
  const { campaign, directory, conversations, decision } = value;
  const p = campaign.parameters;
  const status = campaign.status;
  const counts = campaignCounts(value);
  const material = w.materials.find(m => m.id === p.material);
  const summary = (material?.name ?? decision.sku) + " · " + qty(Number(p.quantity)) + " " + decision.unit;
  const step = approvalStep(value);
  const ready = ["ready_for_evaluation", "completed"].includes(status);
  const active = status === "running" && value.scope === "outreach";
  const pendingCards = conversations.filter(t => t.review && !t.review.resolution && group(t, value) === "Kararınız gerekli");
  const openedThread = conversations.find(t => t.id === (opened ?? queryThread));
  const sources = conversations.flatMap(t => t.messages.filter(m => m.mime && m.sender === "supplier").map(m => ({ t, m })));
  const list = conversations.map(t => ({ t, kind: group(t, value), supplier: w.suppliers.find(s => s.id === t.supplier_id),
    candidate: directory.find(c => c.supplier_id === t.supplier_id) }));
  const ids = campaigns.length ? campaigns : [campaign.id];
  function close() {
    setOpened(undefined);
    if (queryThread) router.replace(href("sourcing"), { scroll: false });
  }
  return <>
    <div className="ix-notice ix-simulation"><Badge tone="ink">SİMÜLASYON</Badge><span>Tedarikçiler ve iletişim kanalları sentetiktir. İlerleme, kaydedilen kampanya ve görüşme işlemlerini gösterir.</span></div>
    {error && <div className="ix-notice warning" role="alert">{error} <Action onClick={reload}>Yeniden dene</Action></div>}
    {ids.length > 1 && <label className="ix-between">Kampanya <select className="ix-select" value={id} disabled={busy} onChange={e => { close(); choose(e.target.value); setFilter("Tümü"); }}>{ids.map(id => <option key={id}>{id}</option>)}</select></label>}
    {step && !conversations.length && <div className="ix-split ix-operation-split">
      <Panel><div className="ix-label">HAZIR TALEP · {campaign.id}</div>
        <h2>{summary}</h2>
        <p>En geç {shortDate(p.deadline, true)} · {p.suppliers.length} adaylı örnek kampanya</p>
        {material?.forecast.suggested != null && <p>Stok hesabı {qty(material.forecast.suggested)} {material.unit} öneriyor. Bu kampanyanın kapsamı {qty(Number(p.quantity))} {material.unit}.</p>}
        {step === "contact" && <p>{counts.discovered} uygun firma bulundu. Kiminle görüşüleceğine siz karar verirsiniz.</p>}
        <CampaignApproval />
      </Panel>
      <Panel><CampaignScope outreach={step === "contact"} /></Panel>
    </div>}
    {(conversations.length > 0 || directory.length > 0 || !step) && <Panel>
      <div className="ix-between">
        <div><small>{campaign.id} · {summary} · en geç {shortDate(p.deadline)}</small>
          <h2>{counts.selected ? counts.answered + " / " + counts.selected + " tedarikçiden yanıt" : status === "running" && value.scope === "discovery" ? "Tedarikçi keşfi sürüyor" : campaignStates[status]}</h2>
        </div>
        <div className="ix-actions">
          {active && <Badge tone="blue"><i className="ix-dot pulse" /> Görüşmeler sürüyor</Badge>}
          {ready && counts.ready > 0 && <Link className="ix-button primary" href={href("offers") + "?campaign=" + encodeURIComponent(campaign.id)}>{counts.ready} teklifi karşılaştır</Link>}
          {step && conversations.length > 0 && <CampaignApproval />}
        </div>
      </div>
      {directory.length > 0 && <p>{counts.selected > 0
        ? counts.discovered + " uygun firma bulundu; görüşmek için " + counts.selected + " firmayı siz onayladınız."
        : counts.discovered + " uygun firma bulundu. Pusula adayları seçiminiz için hazırlıyor."}</p>}
      <StageFlow value={value} />
      <Funnel value={value} />
    </Panel>}
    {pendingCards.length > 0 && <section className="ix-operation-section">
      <div className="ix-label ix-warn-label">İNSAN MÜDAHALESİ GEREKİYOR</div>
      <div className="ix-interventions">{pendingCards.map(t => <Panel key={t.id} className="ix-intervention">
        <div className="ix-between"><b>{t.name}</b><Action onClick={() => setOpened(t.id)}>Görüşme</Action></div>
        <p>{messageSummary(t.messages.find(m => m.id === t.review?.message_id)?.body ?? lastReply(t)?.body ?? interventionText(t))}</p>
        <small>{interventionText(t)} · {t.review?.action}</small>
        <ReviewActions thread={t} />
      </Panel>)}</div>
    </section>}
    {sources.length > 0 && <section className="ix-operation-section">
      <div className="ix-label">GELEN TEKLİF BELGELERİ VE SES KAYITLARI</div>
      <div className="ix-source-cards">{sources.map(({ t, m }) => <Action key={m.id} onClick={() => setOpened(t.id)}>
        <b>{m.mime === "audio/wav" ? "Sesli teklif" : "Görsel teklif"} · {t.name}</b>
        <small>{m.model_analysis?.status === "failed" ? "Model incelemesi tamamlanamadı" :
          m.model_analysis?.origin === "live" ? "Model gözlemi · inceleme gerekli" : "Kaynak kaydı"}</small>
      </Action>)}</div>
    </section>}
    {list.length > 0 && <section className="ix-operation-section">
      <div className="ix-chips" aria-label="Görüşme filtreleri">{filters.map(name => <Action key={name} aria-pressed={filter === name} onClick={() => setFilter(name)}>
        {name} · {name === "Tümü" ? list.length : list.filter(row => row.kind === name).length}
      </Action>)}</div>
      <div className="ix-list">{list.filter(row => filter === "Tümü" || row.kind === filter).map(({ t, kind, supplier, candidate }) =>
        <button className="ix-row conversation-row" key={t.id} onClick={() => setOpened(t.id)}>
          <div className="grow"><b>{t.name}</b><small>{supplier?.city ?? candidate?.evidence.city} · {supplier?.channel ?? candidate?.evidence.channel}</small></div>
          <span className="ix-excerpt">{lastReply(t) ? messageSummary(lastReply(t)!.body) : t.messages.length ? "Bilgi talebi kaydedildi" : "İlk mesaj bekliyor"}</span>
          <Badge tone={kind === "Kısa liste" ? "blue" : kind === "Kararınız gerekli" ? "warning" : kind === "Elenen" ? "red" : threadIsActive(t) ? "blue" : "neutral"}>{label(t, kind)}</Badge>
        </button>)}
        {!list.some(row => filter === "Tümü" || row.kind === filter) && <p className="ix-empty">Bu filtrede görüşme yok.</p>}
      </div>
    </section>}
    {campaign.canManage && !["cancelled", "completed"].includes(status) && <div className="ix-actions ix-operation-controls">
      {status === "awaiting_approval" && <Action disabled={busy} onClick={() => void command({ action: "approve", maxTasks: 1 })}>Sentetik incelemeyi onayla</Action>}
      {status === "draft" && <Action disabled={busy} onClick={() => void command({ action: "submit" })}>Onaya sun</Action>}
      {status === "running" && <Action disabled={busy} onClick={() => void command({ action: "pause" })}>Duraklat</Action>}
      {status === "paused" && <Action disabled={busy} onClick={() => void command({ action: "resume" })}>Devam ettir</Action>}
      {["approved", "running", "paused", "failed", "ready_for_evaluation"].includes(status) && <Action onClick={() => setSecondary("revoke")}>Yetkiyi geri çek</Action>}
      <Action onClick={() => setSecondary("cancel")}>Kampanyayı iptal et</Action>
      <Go to="inventory">Stok tahminini incele</Go>
    </div>}
    {secondary && <Modal title={secondary === "cancel" ? "Kampanya iptal edilsin mi?" : "Kampanya yetkisi geri çekilsin mi?"}
      label={campaign.id} onClose={() => setSecondary(null)}>
      <p>Kampanyanın yürütülmesi durur. Önceki görüşme ve belgeler saklanır.</p>
      <div className="ix-actions"><Action onClick={() => setSecondary(null)}>Vazgeç</Action>
        <Action primary disabled={busy} onClick={() => void command({ action: secondary }).then(ok => { if (ok) setSecondary(null); })}>Onayla</Action></div>
    </Modal>}
    {openedThread && <ConversationDrawer value={value} thread={openedThread} close={close} />}
  </>;
}

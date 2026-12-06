"use client";
import { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { href, opportunityHref } from "../navigation";
import { OpportunityScope, useIndustrial } from "../context";
import type { Conversation, Quote, Workspace } from "../domain";
import { qty, shortDate, statuses } from "../format";
import { answered, funnel, primaryMaterial, supplier } from "../selectors";
import { Authorize, AuthorityScope } from "../components/authorization";
import { Action, Badge, Go, Modal, PageHead, Panel, WorkspaceScreen } from "../components/ui";
import { Evidence } from "../components/evidence";
import { CampaignControl } from "../components/campaign-control";
import { LiveMail } from "../components/live-mail";

function Thread({
  w,
  c,
  onClose,
  openEvidence,
}: {
  w: Workspace;
  c: Conversation;
  onClose: () => void;
  openEvidence: (q: Quote) => void;
}) {
  const s = w.suppliers.find((s) => s.id === c.supplierId),
    q = w.quotes.find((q) => q.supplierId === c.supplierId);
  const { run, busy, mode } = useIndustrial();
  return (
    <Modal title={supplier(w, c.supplierId)} label={s?.city + " · " + s?.channel} drawer onClose={onClose}>
      <Badge>{statuses[c.status]}</Badge>
      <div className="ix-notice">
        <b>Görüşme özeti</b>
        <p>{c.status === "noreply"
          ? c.messages.length === 1 ? "Yanıt gelmedi. Ek mesaj gönderilmedi." : "Yanıt gelmedi. Görüşme kapandı."
          : c.messages.at(-1)?.text}</p>
      </div>
      {c.missing.length > 0 && (
        <div className="ix-notice warning">
          <b>Eksik bilgiler</b>
          {c.missing.map((v) => (
            <p key={v}>· {v}</p>
          ))}
        </div>
      )}
      <div className="ix-label">GÖRÜŞME GEÇMİŞİ{mode === "mock" ? " · SİMÜLE" : ""}</div>
      {c.messages.map((m, i) => (
        <div className={"ix-message " + m.sender} key={i}>
          <small>
            {m.sender === "buyer" ? "Pusula" : supplier(w, c.supplierId)} · {m.at}
          </small>
          <p>{m.text}</p>
        </div>
      ))}
      {c.status === "human" &&
        (c.handoff ? (
          <Badge tone="green">{c.handoff === "taken" ? "Size devredildi" : "Görüşme kapatıldı"}</Badge>
        ) : (
          <div className="ix-actions">
            <Action
              primary
              disabled={busy}
              onClick={() => void run({ type: "handoff", supplierId: c.supplierId, choice: "taken" })}
            >
              Görüşmeyi bana devret
            </Action>
            <Action
              disabled={busy}
              onClick={() => void run({ type: "handoff", supplierId: c.supplierId, choice: "closed" })}
            >
              Görüşmeyi kapat
            </Action>
          </div>
        ))}
      {q && <Action onClick={() => openEvidence(q)}>Kaynak teklifi gör</Action>}
    </Modal>
  );
}
const filters: Record<string, (c: Conversation) => boolean> = {
  Tümü: () => true,
  "Kısa liste": (c) => c.status === "short",
  "Kararınız gerekli": (c) => c.status === "human" && !c.handoff,
  Elenen: (c) => ["tech", "deliv", "stock"].includes(c.status),
  Bekleyen: (c) => ["pending", "noreply", "terms"].includes(c.status),
};
function Sourcing({ w }: { w: Workspace }) {
  const selected = useSearchParams().get("supplier");
  const router = useRouter();
  function select(id: string | null) {
    const query = new URLSearchParams();
    if (flow) query.set("flow", flow);
    if (id) query.set("supplier", id);
    router.replace(href("sourcing") + (query.size ? "?" + query : ""), { scroll: false });
  }
  const [evidence, setEvidence] = useState<Quote | null>(null),
    [filter, setFilter] = useState("Tümü");
  const { mode, run, busy, refresh, flow } = useIndustrial(),
    r = w.rfq;
  const c = r.conversations.find((c) => c.supplierId === selected);
  const needs = r.conversations.filter((c) => c.status === "human" && !c.handoff);
  const summary =
    primaryMaterial(w).name + " · " + qty(r.quantity) + " adet · en geç " + shortDate(r.deadline);
  return (
    <>
      <PageHead label={flow ? "ALIM FIRSATI" : "TEDARİK ARAMA"}
        title={flow ? "İki alternatifle görüşme" : "Uygun tedarikçiyi adım adım bulun."} />
      {w.opportunity && (
        <nav className="ix-actions" aria-label="Tedarik akışı">
          <Link className="ix-button" aria-current={!flow ? "page" : undefined} href={href("sourcing")}>Normal arama · {flow ? "30 aday" : w.rfq.candidates.length + " aday"}</Link>
          <Link className="ix-button" aria-current={flow ? "page" : undefined} href={opportunityHref("sourcing")}>Alım fırsatı · 2 firma</Link>
        </nav>
      )}
      {mode === "mock" && (
        <div className="ix-notice">
          <Badge tone="blue">SİMÜLASYON</Badge>　Tedarikçiler ve iletişim kanalları sentetiktir. Görüşmeler
          demo için hızlandırılır.
        </div>
      )}
      {r.status === "awaiting_approval" ? (
        <Panel>
          <div className="ix-label">HAZIR TALEP · {r.id}</div>
          <h2>{summary}</h2>
          <p>
            Yetki verdiğinizde {r.candidates.length} tedarikçiden stok, teknik uyum ve ticari koşullar
            sorulacak.
          </p>
          <Authorize w={w} />
          <AuthorityScope />
        </Panel>
      ) : (
        <>
          <Panel>
            <div className="ix-between">
              <div>
                <div className="ix-label">{r.id}</div>
                <h2>{summary}</h2>
                <p>
                  {r.conversations.filter(answered).length} / {r.candidates.length} tedarikçiden yanıt
                </p>
              </div>
              {r.status === "completed" ? (
                w.decision.ranking.length > 0 && <Go primary to="offers">
                  {flow && w.decision.ranking.length === 1 ? "Gelen teklifi incele" : w.decision.ranking.length + " teklifi karşılaştır"}
                </Go>
              ) : mode === "mock" ? (
                <Action disabled={busy} onClick={() => void run({ type: "demo-finish" })}>
                  Sonuca atla
                </Action>
              ) : (
                <Action onClick={() => void refresh()}>Durumu yenile</Action>
              )}
            </div>
            {!flow && <div className="ix-funnel">
              {funnel(w).map(([label, n]) => (
                <div key={label}>
                  <small>{label}</small>
                  <b>{n}</b>
                  <div className="ix-track">
                    <i style={{ width: (100 * n) / Math.max(1, r.candidates.length) + "%" }} />
                  </div>
                </div>
              ))}
            </div>}
          </Panel>
          {needs.length > 0 && (
            <section>
              <div className="ix-label section-label">İNSAN MÜDAHALESİ GEREKİYOR</div>
              <div className="ix-split">
                {needs.map((c) => (
                  <div className="ix-notice warning" key={c.supplierId}>
                    <b>{supplier(w, c.supplierId)}</b>
                    <p>{c.messages.find((m) => m.sender === "supplier")?.text}</p>
                    <Action onClick={() => select(c.supplierId)}>Görüşme</Action>
                  </div>
                ))}
              </div>
            </section>
          )}
          {w.quotes.length > 0 && (
            <section>
              <div className="ix-label section-label">GELEN TEKLİF BELGELERİ</div>
              <div className="ix-evidence-cards">
                {w.quotes.map((q) => (
                  <button key={q.id} onClick={() => setEvidence(q)}>
                    <b>{q.source}</b>
                    <span>{supplier(w, q.supplierId)}</span>
                    <small>{q.reference} →</small>
                  </button>
                ))}
              </div>
            </section>
          )}
          <div className="ix-chips">
            {Object.entries(filters).map(([k, f]) => (
              <Action key={k} aria-pressed={filter === k} onClick={() => setFilter(k)}>
                {k} · {r.conversations.filter(f).length}
              </Action>
            ))}
          </div>
          <div className="ix-list">
            {r.conversations.filter(filters[filter]).map((c) => (
              <button
                className="ix-row conversation-row"
                key={c.supplierId}
                onClick={() => select(c.supplierId)}
              >
                <div className="grow">
                  <b>{supplier(w, c.supplierId)}</b>
                  <small>{w.suppliers.find((s) => s.id === c.supplierId)?.channel}</small>
                </div>
                <span className="ix-excerpt">{c.messages.at(-1)?.text}</span>
                <Badge tone={c.status}>
                  {c.handoff ? (c.handoff === "taken" ? "Size devredildi" : "Kapatıldı") : statuses[c.status]}
                </Badge>
              </button>
            ))}
            {!r.conversations.some(filters[filter]) && <p className="ix-empty">Bu filtrede görüşme yok.</p>}
          </div>
        </>
      )}
      {c && !evidence && <Thread w={w} c={c} onClose={() => select(null)} openEvidence={setEvidence} />}
      {evidence && <Evidence w={w} q={evidence} onClose={() => setEvidence(null)} />}
    </>
  );
}
function SelectedSourcing() {
  const query = useSearchParams();
  const opportunity = query.get("flow") === "opportunity";
  const campaign = query.get("campaign") || undefined;
  return (
    <OpportunityScope enabled={opportunity}>
    <WorkspaceScreen>
      {(w) =>
        w.foundation?.dataset === "live" ? (
          <><PageHead label="CANLI TEDARİK" title="Tedarikçilerle teklif görüşmeleri" /><LiveMail key={campaign ?? w.rfq.id} w={w} campaign={campaign} /></>
        ) : w.foundation ? (
          <>
            <PageHead label="TEDARİK ARAMA" title="Uygun tedarikçiyi adım adım bulun." />
            <Suspense fallback={<Panel><p role="status">Kampanya açılıyor…</p></Panel>}>
              <CampaignControl key={w.company.name} w={w} />
            </Suspense>
          </>
        ) : (
          <Sourcing key={w.rfq.id} w={w} />
        )
      }
    </WorkspaceScreen>
    </OpportunityScope>
  );
}

export function SourcingScreen() {
  return <Suspense fallback={<Panel><p role="status">Görüşmeler yükleniyor…</p></Panel>}><SelectedSourcing /></Suspense>;
}

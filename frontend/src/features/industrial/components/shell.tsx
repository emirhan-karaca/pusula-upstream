"use client";
import { useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import Link from "next/link";
import { campaignCounts, useCampaignAgent } from "../campaign-agent";
import { useIndustrial } from "../context";
import { href, screens, screenFor, type Screen } from "../navigation";
import { erpStates, time } from "../format";
import { answered } from "../selectors";
import { ExpertFeed } from "./expert";
import { Action, IndustrialSignIn, Modal } from "./ui";

const entries = Object.entries(screens) as [Screen, string][];
function Brand() {
  return (
    <div className="ix-brand">
      <i aria-hidden="true" />
      <b>Pusula</b>
      <small>SATIN ALMA ASİSTANI</small>
    </div>
  );
}
export function IndustrialShell({ children }: { children: ReactNode }) {
  const { data: w, mode, error, refresh, loading, run, seen, logout, busy, needsLogin } = useIndustrial();
  const { value: operation } = useCampaignAgent();
  const [more, setMore] = useState(false),
    [guide, setGuide] = useState(false);
  const path = usePathname(),
    router = useRouter();
  const active = screenFor(path.split("/").at(-1) ?? "briefing");
  const running = (operation?.campaign.status ?? w?.rfq.status) === "running";
  const counts = campaignCounts(operation);
  const processed = w?.rfq.conversations.filter((c) => c.status !== "pending").length ?? 0;
  const pending = w?.risks.filter((r) => r.severity === "warning" && !r.resolution).length;
  function nav(k: Screen, label: string) {
    const n =
      k === "risk"
        ? pending
        : k === "sourcing" && operation?.scope === "outreach" && running && counts.selected
          ? counts.answered + "/" + counts.selected
        : k === "offers" && operation?.campaign.status === "ready_for_evaluation"
          ? counts.ready
        : k === "offers" && w?.rfq.status === "completed" && (!w.order || w.order.status === "draft")
          ? w.decision.ranking.length
          : undefined;
    return (
      <Link
        aria-current={active === k ? "page" : undefined}
        key={k}
        href={href(k)}
        onClick={() => setMore(false)}
      >
        {label}
        {!!n && <small>{n}</small>}
      </Link>
    );
  }
  const guideSteps: [Screen, string, boolean][] = w
    ? [
        ["erp", "ERP verileri alınır", !!w.erp.lastSync],
        [
          "briefing",
          "Kritik stok ihtiyacı belirlenir",
          w.materials.some((m) => m.forecast.level === "critical") || w.rfq.status !== "awaiting_approval",
        ],
        ["inventory", "Mevcut teslim süresini incele", seen.includes("inventory")],
        ["sourcing", "Ön görüşme yetkisini ver", w.rfq.status !== "awaiting_approval"],
        ["sourcing", "Tedarikçi yanıtlarını topla", w.rfq.status === "completed"],
        ["sourcing", "Kaynak teklifi incele", seen.includes("evidence")],
        ["offers", "Kesin koşulları karşılaştır", seen.includes("offers")],
        ["offers", "Tercih kriterlerini değerlendir", seen.includes("criteria")],
        ["offers", "Sipariş taslağını incele", !!w.order],
        [
          "offers",
          "Seçilen siparişi onayla",
          w.order?.status === "ordered" || w.order?.status === "received",
        ],
        ["documents", "Alımı kaydet ve tasarrufu gör", w.purchases.some((purchase) => !!purchase.comparison)],
      ]
    : [];
  return (
    <div className="industrial">
      <aside className="ix-sidebar">
        <Brand />
        <div className="ix-company">
          <b>{w?.company.name ?? "Satın alma çalışma alanı"}</b>
          <small>
            {w ? w.company.location + " · " + w.company.buyer + ", Satın alma" : "İşletme bilgisi bekleniyor"}
          </small>
        </div>
        <nav aria-label="Ana menü">
          {entries.map(([k, l]) => (
            <div key={k} className={k === "expert" ? "ix-expert-nav" : undefined}>
              {nav(k, l)}
            </div>
          ))}
          <a href="/sim/" target="_blank" rel="noreferrer">
            Pazar simülasyonu ↗
          </a>
        </nav>
        <Link className="ix-connection" href={href("erp")}>
          <b>
            <i className={"ix-dot " + (w?.erp.status === "connected" ? "green" : "off")} />
            {w ? w.erp.name + " · " + erpStates[w.erp.status].toLocaleLowerCase("tr") : "ERP bağlantısı"}
          </b>
          <small>
            {w?.erp.lastSync
              ? "Son senkron " + time(w.erp.lastSync) + (w.erp.readOnly ? " · salt okuma" : "")
              : "Senkron bilgisi bekleniyor"}
          </small>
        </Link>
      </aside>
      <div className="ix-mobile-head">
        <div>
          <Brand />
          {w && <small>{w.company.name.split(" ").slice(0, 2).join(" ")}</small>}
        </div>
        <Link href={href("expert")}>
          <i className="ix-dot" /> Pusula asistan
        </Link>
      </div>
      <main className="ix-main">
        <div className="ix-strip">
          <i className={"ix-dot " + (running ? "pulse" : "")} />
          <b>{running ? "Pusula çalışıyor" : w ? "Pusula izlemede" : "Çalışma alanı"}</b>
          <span>
            {w
              ? running && w.foundation
                ? (operation?.scope === "outreach" && counts.selected
                  ? counts.selected + " tedarikçiyle ön görüşme · " + counts.answered + "/" + counts.selected + " yanıt"
                  : "Kampanya yürütülüyor")
                : running
                ? w.rfq.conversations.filter(answered).length +
                  " / " +
                  w.rfq.candidates.length +
                  " yanıt · ön görüşme"
                : w.materials.length +
                  " malzeme · " +
                  w.suppliers.filter((s) => s.history).length +
                  " tedarikçi" +
                  (w.erp.lastSync ? " · son ERP senkronu " + time(w.erp.lastSync) : "")
              : "Çalışma alanı açılıyor"}
          </span>
          <small>{mode === "mock" ? "DEMO · SENTETİK" : w?.foundation?.dataset === "live" ? "CANLI PİLOT" : "API MODU"}</small>
          <form method="post" action={mode === "mock" ? "/industrial/mode?view=live" : "/industrial/mode?view=demo"} className="ix-mode-form">
            <button type="submit" className="ix-session-end ix-mode-switch" disabled={busy}>
              {mode === "mock" ? "Canlı sürüme geç" : "Demo sürüme geç"}
            </button>
          </form>
          {w?.foundation && (
            <button type="button" disabled={busy} className="ix-session-end" onClick={() => void logout()}>
              Çıkış
            </button>
          )}
          {running && w && !w.foundation && (
            <progress
              className="ix-strip-progress"
              aria-label="Görüşme ilerlemesi"
              value={processed}
              max={w.rfq.candidates.length || 1}
            />
          )}
          {running && operation?.scope === "outreach" && counts.selected > 0 && (
            <progress className="ix-strip-progress" aria-label="Görüşme ilerlemesi"
              value={counts.selected - counts.active} max={counts.selected} />
          )}
        </div>
        <div className="ix-content">
          {error && w && (
            <div role="alert" className="ix-notice warning">
              {error} <Action onClick={() => void refresh()}>Yenile</Action>
            </div>
          )}
          {needsLogin ? <IndustrialSignIn /> : children}
        </div>
      </main>
      <aside className="ix-rail" aria-label="Pusula asistan">
        <Link href={href("expert")} className="ix-rail-head">
          <i className="ix-orb" />
          <div>
            <b>Pusula asistan</b>
            <small>Pusula’nın sizin için yaptıkları</small>
          </div>
          <i className="ix-dot" />
        </Link>
        {w ? (
          <ExpertFeed w={w} rail />
        ) : (
          <small>{loading ? "Kayıtlar yükleniyor" : "Gösterilecek faaliyet yok."}</small>
        )}
        <small className="ix-rail-note">
          Pusula bilgi toplar, karşılaştırır ve önerir. Sipariş veya ticari taahhüt yalnızca sizin onayınızla
          oluşur.
        </small>
      </aside>
      <nav className="ix-mobile-nav" aria-label="Mobil menü">
        {nav("briefing", "Bugün")}
        {nav("inventory", "Stok")}
        <Link className="ix-add" href={href("documents")} aria-label="Belge ve ses">
          +
        </Link>
        {nav("sourcing", "Tedarik")}
        <button onClick={() => setMore(true)}>Daha</button>
      </nav>
      {mode === "mock" && w && (
        <button className="ix-guide" onClick={() => setGuide(true)}>
          {guideSteps.filter((x) => x[2]).length}/{guideSteps.length} · Jüri senaryosu
        </button>
      )}
      {more && (
        <Modal title="Diğer ekranlar" onClose={() => setMore(false)}>
          <nav className="ix-menu-list">{entries.map(([k, l]) => nav(k, l))}</nav>
        </Modal>
      )}
      {guide && (
        <Modal title="Jüri senaryosu" label="SENTETİK DEMO" onClose={() => setGuide(false)}>
          <div className="ix-menu-list">
            {guideSteps.map(([k, l, done], i) => (
              <Link key={l} href={href(k)} onClick={() => setGuide(false)}>
                {done ? "✓" : String(i + 1).padStart(2, "0")}　{l}
              </Link>
            ))}
          </div>
          <Action
            onClick={async () => {
              if (await run({ type: "demo-reset" })) {
                setGuide(false);
                router.push(href("briefing"));
              }
            }}
          >
            Demoyu başa al
          </Action>
        </Modal>
      )}
    </div>
  );
}

"use client";
import Link from "next/link";
import { campaignCounts, unresolvedInterventions, useCampaignAgent } from "../campaign-agent";
import type { Material, Workspace } from "../domain";
import { useIndustrial } from "../context";
import { money, monthsIncluded, num, qty, shortDate, time } from "../format";
import { href } from "../navigation";
import { answered, primaryMaterial, supplier, unitChange } from "../selectors";
import { Authorize } from "../components/authorization";
import { CampaignApproval, approvalStep } from "../components/campaign-approval";
import { Opportunity } from "../components/purchase-opportunity";
import { LiveOpportunityCards } from "../components/live-mail";
import { Badge, Go, PageHead, Panel, WorkspaceScreen } from "../components/ui";

function Timeline({ w, material }: { w: Workspace; material?: Material }) {
  const m = material ?? primaryMaterial(w);
  const base = material ? m.forecast.coverDays : m.forecast.baseDays;
  const lead = m.forecast.leadCalendarDays ?? m.stock.leadDays;
  const start = m.forecast.asOf ?? w.asOf;
  if (base === null) return null;
  const range = Math.max(14, Math.ceil(lead + 2), Math.ceil(base + 2));
  const at = (days: number) => Math.min(100, (100 * days) / range) + "%";
  const date = (days: number) =>
    shortDate(new Date(Date.parse(start) + Math.ceil(days) * 86400000).toISOString().slice(0, 10));
  const depletion = material ? m.forecast.outDate && shortDate(m.forecast.outDate) : date(base);
  const delivery = material ? m.forecast.leadDate && shortDate(m.forecast.leadDate) : date(lead);
  if (!depletion || !delivery) return null;
  const placed = w.order && w.order.status !== "draft";
  return (
    <div
      className="ix-timeline"
      role="img"
      aria-label={"Tahmini tükenme " + depletion + ", mevcut tedarikçi teslimi " + delivery}
    >
      <div className="track" />
      <div className="covered" style={{ width: at(base) }} />
      {lead > base && <div className="gap" style={{ left: at(base), width: at(lead - base) }} />}
      <strong style={{ left: at(base) }}>Tükenme ~{depletion}</strong>
      <span className="arrival" style={{ left: at(lead) }}>
        {supplier(w, m.incumbentId).split(" ")[0]} teslim {delivery}
      </span>
      <small>{material ? shortDate(start) : "Bugün"}</small>
      <small className="end">{date(range)}</small>
      {placed && w.order && (
        <p>
          Seçilen teklif · {supplier(w, w.order.supplierId)} ·{" "}
          {w.order.status === "received"
            ? "Mal kabulü kaydedildi"
            : shortDate(w.order.deliveryDate) + " beklenen giriş"}
        </p>
      )}
    </div>
  );
}
function Brief({ w }: { w: Workspace }) {
  const m = primaryMaterial(w),
    { rfq, order } = w;
  const materialTitle = m.name.replace(/^Sabit bilyalı rulman (.+)$/, "$1 rulman");
  const baseDays = m.forecast.baseDays ?? 0;
  const idle = rfq.status === "awaiting_approval",
    active = rfq.status === "running",
    placed = order && order.status !== "draft";
  const count = w.decision.ranking.length,
    gap = Math.max(0, m.stock.leadDays - Math.floor(baseDays));
  const risk = w.risks.find((r) => r.severity === "warning" && !r.resolution);
  const risks = w.materials.filter((x) => ["critical", "late"].includes(x.forecast.level));
  const critical = w.materials.filter((x) => x.forecast.level === "critical").length;
  const greeting = placed
    ? m.category + " siparişini takip ediyorum."
    : active
      ? "Tedarikçilerle görüşüyorum."
      : idle
        ? critical === 1
          ? "Bugün bir kritik konu var."
          : critical
            ? critical + " kritik malzeme var."
            : "Bugünkü stok durumu hazır."
        : count + " teklif kararınızı bekliyor.";
  const headline = placed
    ? order.status === "received"
      ? "Teslimat kaydedildi"
      : "Sipariş onaylandı, teslimat bekleniyor"
    : active
      ? rfq.conversations.filter(answered).length +
        " / " +
        rfq.candidates.length +
        " tedarikçiden yanıt alındı"
      : idle
        ? materialTitle + " " + qty(baseDays) + " gün içinde tükenebilir"
        : count + " uygun teklif hazır";
  const body = placed
    ? supplier(w, order.supplierId) +
      " · " +
      qty(order.quantity) +
      " adet · " +
      shortDate(order.deliveryDate) +
      " planlanan teslim."
    : idle
      ? "Mevcut tedarikçi " +
        supplier(w, m.incumbentId) +
        " " +
        m.stock.leadDays +
        " günde teslim ediyor. Bugün sipariş verilse bile " +
        m.line.split(" · ")[0] +
        "’de yaklaşık " +
        gap +
        " gün duruş riski var."
      : active
        ? "Stok, teknik uyum ve ticari koşullar toplanıyor."
        : "Kesin gereksinimleri karşılayan teklifleri kanıtları ve ticari koşullarıyla inceleyin.";
  const cta = idle ? (
    <Authorize w={w} label="Alternatif tedarikçilerle görüşmeyi onayla" />
  ) : (
    <Go primary to={active ? "sourcing" : "offers"}>
      {placed ? "Siparişi incele" : active ? "Görüşmeleri izle" : "Teklifleri karşılaştır"}
    </Go>
  );
  const link = (id: string) => href("inventory") + "?material=" + encodeURIComponent(id);
  const other = w.materials.filter((x) => x.id !== m.id && x.forecast.level !== "ok");
  const actions = [
    {
      title: idle ? m.category + " için alternatif görüşmeleri onaylayın" : headline,
      why: idle
        ? "Stok " +
          qty(baseDays) +
          " gün, mevcut teslim " +
          m.stock.leadDays +
          " gün. " +
          rfq.candidates.length +
          " tedarikçiden bilgi toplanabilir."
        : body,
      control: idle ? (
        <Authorize w={w} label="Onayla →" primary={false} />
      ) : (
        <Go to={active ? "sourcing" : "offers"}>İncele →</Go>
      ),
    },
    ...other.slice(0, 1).map((x) => ({
      title: x.category + " için bugün sipariş verin",
      why:
        "Stok " +
        num(x.forecast.coverDays ?? 0) +
        " gün, tedarik " +
        x.stock.leadDays +
        " gün. Önerilen miktar " +
        qty(x.forecast.suggested ?? 0) +
        " " +
        x.unit +
        ".",
      control: (
        <Link className="ix-button" href={link(x.id)}>
          Analiz →
        </Link>
      ),
    })),
    ...(risk
      ? [
          {
            title: risk.title.split(" · ")[0] + " · " + risk.kind,
            why: risk.body,
            control: <Go to="risk">İncele →</Go>,
          },
        ]
      : []),
    ...other.slice(1, 2).map((x) => ({
      title: x.category + " · " + shortDate(x.forecast.reorderDate ?? w.asOf) + " tarihine kadar sipariş",
      why: "Güvenlik stoğu için önerilen miktar " + qty(x.forecast.suggested ?? 0) + " " + x.unit + ".",
      control: (
        <Link className="ix-button" href={link(x.id)}>
          Analiz →
        </Link>
      ),
    })),
  ];
  const metrics = [
    ["Tükenme riski", risks.length + " malzeme", risks.map((x) => x.category).join(" · ")],
    [
      "Aktif görüşmeler",
      String(
        rfq.conversations.filter(
          (c) => c.status === "pending" || (c.status === "human" && !c.handoff) || c.status === "terms",
        ).length,
      ),
      idle ? "Onay bekleniyor" : rfq.id,
    ],
    ["Onay bekleyen teklif", String(placed ? 0 : count), count ? m.category : "—"],
    [
      "Önlenebilecek aksama",
      m.line.split(" · ")[0] + " · ~" + gap + " gün",
      order?.status === "received"
        ? "Mal kabulü kaydedildi"
        : placed
          ? "Teslimat teyidi bekleniyor"
          : "Tahmini · tüketim sabit kalırsa",
    ],
  ];
  return (
    <>
      <PageHead
        label={
          "SABAH BRİFİNGİ · " +
          new Date(w.asOf + "T12:00:00Z")
            .toLocaleDateString("tr-TR", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })
            .toLocaleUpperCase("tr")
        }
        title={"Günaydın " + w.company.greeting + ". " + greeting}
      />
      <section className="ix-hero">
        <div className="hero-body">
          <Badge tone={idle ? "red" : "blue"}>
            {idle
              ? "KRİTİK · TÜKENME RİSKİ"
              : active
                ? "GÖRÜŞMELER SÜRÜYOR"
                : placed
                  ? "SİPARİŞ TAKİBİ"
                  : "ONAYINIZI BEKLİYOR"}
          </Badge>
          <h2>{headline}</h2>
          <p>{body}</p>
          <Timeline w={w} />
        </div>
        <footer>
          {cta}
          <Link className="ix-button" href={link(m.id)}>
            Analizi gör
          </Link>
        </footer>
      </section>
      <Opportunity w={w} />
      <div className="ix-kpis">
        {metrics.map(([k, v, s]) => (
          <div key={k}>
            <small>{k}</small>
            <b>{v}</b>
            <small>{s}</small>
          </div>
        ))}
      </div>
      <div>
        <div className="ix-label section-label">BUGÜN ÖNERDİĞİM AKSİYONLAR</div>
        <div className="ix-list">
          {actions.map((a, i) => (
            <div className="ix-row" key={a.title}>
              <span className="ix-index">{String(i + 1).padStart(2, "0")}</span>
              <div className="grow">
                <b>{a.title}</b>
                <p>{a.why}</p>
              </div>
              {a.control}
            </div>
          ))}
        </div>
      </div>
      <div className="ix-split">
        <Panel>
          <div className="ix-label">TASARRUF</div>
          <div className="ix-split savings">
            <div>
              <Badge tone="ink">GERÇEKLEŞEN</Badge>
              <h2>{money(w.savings.realized)}</h2>
              <small>Kaynak kayıtlara göre</small>
            </div>
            <div>
              <Badge tone="green">POTANSİYEL</Badge>
              <h2>{money(w.savings.potentialMonthly)}/ay</h2>
              <small>{money(w.savings.potentialMonthly * 12)}/yıl · gerçekleşmedi</small>
            </div>
          </div>
          <small>{w.savings.source}</small>
        </Panel>
        <Panel>
          <div className="ix-label">
            MALİYET DEĞİŞİMİ · {monthsIncluded(w.reporting.priceFrom, w.reporting.priceTo)} AY
          </div>
          {w.materials.map((x) => {
            const p = unitChange(x.previousPrice, x.currentPrice);
            return (
              <div className="ix-cost" key={x.id}>
                <span>{x.name}</span>
                <i>
                  <b
                    style={{
                      width: Math.min(100, Math.abs(p ?? 0) * 6) + "%",
                      background:
                        (p ?? 0) > 5 ? "var(--ix-red)" : (p ?? 0) < 0 ? "var(--ix-green)" : "#90949c",
                    }}
                  />
                </i>
                <code>{p === null ? "—" : (p > 0 ? "+" : "") + "%" + num(p, 1)}</code>
              </div>
            );
          })}
        </Panel>
      </div>
    </>
  );
}
export function BriefingScreen() {
  const { mode } = useIndustrial();
  return (
    <WorkspaceScreen>
      {(w) => {
        if (mode === "mock") return <Brief w={w} />;
        if (w.foundation) return <InventoryBriefing w={w} />;
        return <Panel><p role="status">Backend bu çalışma alanı için stok brifingi sunmuyor.</p></Panel>;
      }}
    </WorkspaceScreen>
  );
}

function InventoryBriefing({ w }: { w: Workspace }) {
  const { value } = useCampaignAgent();
  const counts = campaignCounts(value);
  const recommendations = w.foundation?.recommendations ?? [];
  const first = recommendations[0];
  const material = w.materials.find((item) => item.id === first?.materialId);
  const critical = new Set(recommendations.filter(item => item.level === "critical").map(item => item.materialId)).size;
  const step = approvalStep(value);
  const waiting = unresolvedInterventions(value).length + Number(!!step) +
    Number(value?.campaign.status === "ready_for_evaluation" && counts.ready > 0);
  const finished = w.activity.filter(event => event.kind === "done").length;
  const canStart = !!step && value?.campaign.parameters.material === material?.id;
  const heading = critical === 1 ? "Bugün bir kritik konu var." :
    critical > 1 ? "Bugün " + critical + " kritik konu var." : "Bugünkü satın alma görünümü hazır.";
  const analysis = (id: string) => href("inventory") + "?material=" + encodeURIComponent(id);
  return (
    <>
      <PageHead
        label={"SABAH BRİFİNGİ · " + shortDate(w.asOf, true).toLocaleUpperCase("tr")}
        title={"Günaydın " + w.company.greeting + ". " + heading}
        sub={
          "Son güncelleme " +
          shortDate(w.updatedAt, true) +
          " " +
          time(w.updatedAt) +
          " · " + w.erp.name
        }
      />
      <section className="ix-hero">
        <div className="hero-body">
          {first && (
            <Badge tone={first.level === "critical" ? "red" : "warning"}>
              {first.level === "critical" ? "KRİTİK · TÜKENME RİSKİ" : "STOK ÖNERİSİ"}
            </Badge>
          )}
          <h2>{first && material ? material.name + (first.level === "critical" && material.forecast.coverDays != null
            ? " " + qty(material.forecast.coverDays) + " gün içinde tükenebilir" : "") : "Açık stok önerisi yok"}</h2>
          {first && (
            <p>
              {first.reason} {first.action}
              {material && material.forecast.coverDays != null &&
                (material.forecast.leadCalendarDays ?? material.stock.leadDays) > material.forecast.coverDays &&
                " Mevcut termin, stok tükenme tahminini aşıyor. Üretim hattında aksama riski var."}
            </p>
          )}
          {material && <Timeline w={w} material={material} />}
        </div>
        <footer>
          {canStart && <CampaignApproval />}
          {value?.campaign.status === "running" && <Go to="sourcing" primary>Kampanyayı izle</Go>}
          {material ? (
            <Link className={"ix-button" + (canStart ? "" : " primary")} href={analysis(material.id)}>
              Analizi gör
            </Link>
          ) : (
            <Go to="inventory">Stok zekâsını aç</Go>
          )}
        </footer>
      </section>
      {w.foundation?.dataset === "live" && <LiveOpportunityCards />}
      <div className="ix-kpis">
        <div>
          <small>Tükenme riski</small>
          <b>{critical} malzeme</b>
        </div>
        <div>
          <small>Aktif görüşmeler</small>
          <b>{value ? counts.active : "—"}</b>
          <small>{counts.selected ? counts.answered + " yanıt veren tedarikçi" : value?.campaign.id ?? (w.foundation?.dataset === "live"
            ? "Canlı görüşmeleri Tedarik arama ekranında yönetin" : "Kampanya bilgisi bekleniyor")}</small>
        </div>
        <div>
          <small>Onay bekleyen işler</small>
          <b>{value ? waiting : "—"}</b>
        </div>
        <div>
          <small>Tamamlanan işler</small>
          <b>{finished}</b>
          <small>Uzman Masası’ndaki kayıtlar</small>
        </div>
      </div>
      <div>
        <div className="ix-label section-label">BUGÜN ÖNERDİĞİM AKSİYONLAR</div>
        {recommendations.length > 0 && (
          <div className="ix-list">
            {recommendations.map((rec, index) => (
              <div className="ix-row" key={rec.id}>
                <span className="ix-index">{String(index + 1).padStart(2, "0")}</span>
                <div className="grow">
                  <b>
                    {w.materials.find((m) => m.id === rec.materialId)?.name} · {rec.action}
                  </b>
                  <p>{rec.reason}</p>
                  <small>
                    {rec.source} · {shortDate(rec.createdAt)} {time(rec.createdAt)}
                  </small>
                </div>
                <Link className="ix-button" href={analysis(rec.materialId)}>
                  Analiz →
                </Link>
              </div>
            ))}
          </div>
        )}
      </div>
    </>
  );
}

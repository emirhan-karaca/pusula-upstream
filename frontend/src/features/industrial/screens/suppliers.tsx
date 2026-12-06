"use client";
import Link from "next/link";
import { useState } from "react";
import { useCampaignAgent } from "../campaign-agent";
import type { Workspace } from "../domain";
import { money, num, qty, shortDate } from "../format";
import { href } from "../navigation";
import { supplierDisplayName } from "../supplier-display";
import { threadStatus } from "../components/outreach-records";
import { Action, Badge, Grid, PageHead, Panel, WorkspaceScreen } from "../components/ui";

function Directory({ w }: { w: Workspace }) {
  const historical = w.suppliers.filter((s) => s.history);
  const { value } = useCampaignAgent();
  const [view, setView] = useState<"history" | "discovery">("history");
  const newcomers = w.suppliers.filter(
    (s) => !s.history && w.quotes.some((q) => q.supplierId === s.id) && w.rfq.status === "completed",
  );
  const [id, setId] = useState(w.materials.find((m) => m.id === w.rfq.materialId)?.incumbentId);
  const list = w.foundation ? view === "history" ? historical : (value?.directory ?? [])
    .filter(c => !historical.some(s => s.id === c.supplier_id))
    .map(c => w.suppliers.find(s => s.id === c.supplier_id) ?? {
      id: c.supplier_id, name: c.evidence.name, city: c.evidence.city, category: c.evidence.category,
      channel: c.evidence.channel, history: null, concentration: undefined,
    }) : [...historical, ...newcomers];
  const s = list.find((s) => s.id === id) ?? list[0],
    h = s?.history;
  const activeThread = value?.conversations.find(t => t.supplier_id === s?.id);
  return (
    <>
      <PageHead
        label="FİRMA REHBERİ"
        title="Çalıştığınız ve yeni bulduğunuz firmalar."
        sub="Sipariş, kalite ve teslimat bilgileri yalnızca kendi kayıtlarınızdan gelir."
      />
      {w.foundation && <div className="ix-chips">
        <Action aria-pressed={view === "history"} onClick={() => setView("history")}>İş ortakları · {historical.length}</Action>
        <Action aria-pressed={view === "discovery"} onClick={() => setView("discovery")}>Keşfedilen adaylar</Action>
      </div>}
      <div className="ix-directory">
      <Panel className="flush">
        <div className="ix-scroll">
          <table>
            <thead>
              <tr>
                {["Firma", "Sipariş", "Zamanında", "Kusur", "Harcama"].map((x) => (
                  <th key={x}>{x}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {list.map((v) => (
                <tr key={v.id} className={v.id === s?.id ? "selected" : undefined}>
                  <td>
                    <button
                      className="ix-text-button"
                      aria-pressed={v.id === s?.id}
                      onClick={() => setId(v.id)}
                    >
                      {supplierDisplayName(v.name)}
                    </button>
                    <small>{v.category}</small>
                  </td>
                  <td>{v.history?.orders ?? "—"}</td>
                  <td>{v.history?.onTime != null ? "%" + num(v.history.onTime) : "—"}</td>
                  <td>{v.history?.defects != null ? "%" + num(v.history.defects, 1) : "—"}</td>
                  <td>{v.history ? money(v.history.spend) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!list.length && <p className="ix-empty">{view === "discovery" ? "Henüz bu kampanya için yeni aday kaydı yok." : "Geçmişi bulunan tedarikçi kaydı yok."}</p>}
      </Panel>
      {s && (
        <Panel>
          <div className="ix-between">
            <h2>{supplierDisplayName(s.name)}</h2>
            <Badge>{h ? "ERP kaydı" : w.foundation ? "Tedarikçi dizini" : "Yeni görüşme"}</Badge>
          </div>
          <p>
            {s.category} · {s.city} · {s.channel}
            {h && !w.foundation ? " · " + h.since + "’den beri" : ""}
          </p>
          {h?.contact && h.contact !== "—" && <small>{h.contact}</small>}
          {w.foundation && !h && <div className="ix-notice">Bu tedarikçi için işletmenizin kayıtlarında teslimat veya kalite geçmişi yok.</div>}
          {s.concentration && <div className="ix-notice">
            {w.materials.find(m => m.id === s.concentration?.materialId)?.name ?? "Malzeme"} alımlarındaki harcamanın %{num(s.concentration.percent, 1)}’i bu tedarikçide.
          </div>}
          <Grid
            items={[
              ["Sipariş · " + w.reporting.historyMonths + " ay", h?.orders ?? "Geçmiş yok"],
              ["Zamanında teslim", h?.onTime != null ? "%" + num(h.onTime) : "Bilinmiyor"],
              ["Kusur oranı", h?.defects != null ? "%" + num(h.defects, 1) : "Bilinmiyor"],
              ["Ort. teslim", h?.lead && h.lead !== "—" ? h.lead : "Kayıt yok"],
              ["Harcama · " + w.reporting.historyMonths + " ay", h ? money(h.spend) : "—"],
              ["İade", h?.returns && h.returns !== "—" ? h.returns : "Kayıt yok"],
            ]}
          />
          {h?.note && <div className="ix-notice">{h.note}</div>}
          {activeThread && <Link className="ix-button" href={href("sourcing") + "?thread=" + activeThread.id}>
            {threadStatus[activeThread.status] ?? "Görüşme kaydı"} · Görüşmeyi aç
          </Link>}
          <div className="ix-label">SON SATIN ALMALAR</div>
          {w.purchases
            .filter((p) => p.supplierId === s.id)
            .map((p) => (
              <div className="ix-row" key={p.id}>
                <small>{shortDate(p.date)}</small>
                <span className="grow">
                  {w.materials.find((m) => m.id === p.materialId)?.name} · {qty(p.quantity)}
                </span>
                <b>{money(p.total, 2)}</b>
              </div>
            ))}
          {!w.purchases.some((p) => p.supplierId === s.id) && <small>Bu dönemde satın alma kaydı yok.</small>}
        </Panel>
      )}
      </div>
    </>
  );
}
export function SuppliersScreen() {
  return <WorkspaceScreen>{(w) => <Directory w={w} />}</WorkspaceScreen>;
}

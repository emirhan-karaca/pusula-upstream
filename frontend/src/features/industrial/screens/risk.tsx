"use client";
import { useState } from "react";
import { useIndustrial } from "../context";
import type { Workspace } from "../domain";
import { money, monthName, num, qty, shortDate } from "../format";
import { supplier, unitChange } from "../selectors";
import { Action, Badge, Go, PageHead, Panel, WorkspaceScreen } from "../components/ui";

function Risks({ w }: { w: Workspace }) {
  const [tab, setTab] = useState("Uyarılar");
  const { run, busy } = useIndustrial();
  return (
    <>
      <PageHead label="SATIN ALMA VE RİSK MERKEZİ" title="Kontrol edilmesi gerekenler." />
      <div className="ix-tabs">
        {["Uyarılar", "Maliyet değişimleri", "Satın alma kayıtları"].map((t) => (
          <button key={t} aria-pressed={t === tab} onClick={() => setTab(t)}>
            {t}
          </button>
        ))}
      </div>
      {tab === "Uyarılar" && w.foundation && (
        <Panel>
          <p>Stok önerileri Brifing ekranında. Satın alma risk incelemesi sonraki fazda açılacak.</p>
          <Go to="briefing">Brifinge dön</Go>
        </Panel>
      )}
      {tab === "Uyarılar" &&
        w.risks.map((r) => (
          <Panel key={r.id}>
            <div className="ix-between">
              <Badge tone={r.resolution ? "green" : r.severity}>{r.kind}</Badge>
              <small>
                {r.resolution ? "İncelendi" : r.severity === "warning" ? "Şüphe · doğrulanmadı" : "Bilgi"}
              </small>
            </div>
            <h2>{r.title}</h2>
            <p>{r.body}</p>
            {r.resolution ? (
              <div className="ix-notice">{r.resolution}</div>
            ) : (
              <div className="ix-actions">
                {r.actions.map((a, i) => (
                  <Action
                    key={a}
                    primary={!i}
                    disabled={busy}
                    onClick={() => void run({ type: "resolve-risk", riskId: r.id, choice: a })}
                  >
                    {a}
                  </Action>
                ))}
                {!r.actions.length && <Go to="suppliers">Tedarikçileri gör</Go>}
              </div>
            )}
          </Panel>
        ))}
      {tab === "Maliyet değişimleri" && (
        <Panel className="flush">
          <div className="ix-scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Malzeme",
                    monthName(w.reporting.priceFrom),
                    monthName(w.reporting.priceTo),
                    "Değişim",
                  ].map((x) => (
                    <th key={x}>{x}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {w.materials.map((m) => (
                  <tr key={m.id}>
                    <td>{m.name}</td>
                    <td>{money(m.previousPrice, 2)}</td>
                    <td>{money(m.currentPrice, 2)}</td>
                    <td>
                      {m.previousPrice ? "%" + num(unitChange(m.previousPrice, m.currentPrice)!, 1) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
      {tab === "Satın alma kayıtları" && (
        <Panel className="flush">
          <div className="ix-scroll">
            <table>
              <thead>
                <tr>
                  {["Tarih", "Tedarikçi", "Malzeme", "Miktar", "Birim fiyat", "Tutar", "Kaynak"].map((t) => (
                    <th key={t}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {w.purchases.map((p) => {
                  const m = w.materials.find((m) => m.id === p.materialId);
                  return (
                    <tr key={p.id}>
                      <td>{shortDate(p.date)}</td>
                      <td>{supplier(w, p.supplierId)}</td>
                      <td>{m?.name}</td>
                      <td>
                        {qty(p.quantity)} {m?.unit}
                      </td>
                      <td>{money(p.price, 2)}</td>
                      <td>{money(p.total, 2)}</td>
                      <td>
                        {p.source}
                        <small>{p.id}</small>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </>
  );
}
export function RiskScreen() {
  return <WorkspaceScreen>{(w) => <Risks w={w} />}</WorkspaceScreen>;
}

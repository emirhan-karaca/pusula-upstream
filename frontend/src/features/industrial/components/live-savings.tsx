"use client";

import { useEffect, useState } from "react";
import { z } from "zod";
import { read } from "../api";
import { useIndustrial } from "../context";
import type { Workspace } from "../domain";
import { money, shortDate } from "../format";
import { supplier } from "../selectors";
import { Action, Panel } from "./ui";

const endpoint = "/api/v2/industrial/purchase-savings";
const schema = z.array(z.object({
  id: z.string(), baseline_id: z.string(), difference: z.coerce.number(),
}));

export function LiveSavings({ w }: { w: Workspace }) {
  const { apiBase } = useIndustrial();
  const [rows, setRows] = useState<z.infer<typeof schema>>([]);
  const [purchase, setPurchase] = useState("");
  const [baseline, setBaseline] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void read(endpoint, { signal: controller.signal }, apiBase).then((result) => {
      if (!controller.signal.aborted) setRows(schema.parse(result));
    }).catch(() => { if (!controller.signal.aborted) setError("Tasarruf kayıtları alınamadı."); });
    return () => controller.abort();
  }, [apiBase]);
  const actual = w.purchases.find((row) => row.id === purchase);
  const baselines = w.purchases.filter((row) => actual && row.materialId === actual.materialId
    && row.date < actual.date && row.supplierId !== actual.supplierId);
  const label = (row: Workspace["purchases"][number]) => [
    row.id, shortDate(row.date), supplier(w, row.supplierId), money(row.price, 2) + "/birim",
  ].join(" · ");
  const difference = rows.reduce((sum, row) => sum + Math.round(row.difference * 100), 0);
  return <Panel>
    <h2>Gerçekleşen satın alma maliyeti</h2>
    <p>Kendi kayıtlarınızdan aynı malzemenin önceki ve yeni alımını eşleştirin.</p>
    {rows.length > 0 && <>
      <b>{money(Math.abs(difference), 2)} {difference >= 0 ? "net tasarruf" : "net ek maliyet"}</b>
      {rows.map((row) => <small key={row.id}>{row.baseline_id} / {row.id} · {money(Math.round(row.difference * 100), 2)}</small>)}
    </>}
    {w.foundation?.canSync && <form className="ix-access-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setBusy(true);
      setError("");
      try {
        setRows(schema.parse(await read(endpoint, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ purchase, baseline, freight: fields.get("freight"), confirmed }),
        }, apiBase)));
        setPurchase(""); setBaseline(""); setConfirmed(false);
      } catch (reason) { setError(reason instanceof Error ? reason.message : "Karşılaştırma kaydedilemedi."); }
      finally { setBusy(false); }
    }}>
      <label>Yeni alım <select value={purchase} onChange={(event) => {
        setPurchase(event.target.value); setBaseline(""); setConfirmed(false);
      }} required><option value="">Kayıt seçin</option>{w.purchases.filter((item) => !rows.some((row) => row.id === item.id))
        .map((item) => <option value={item.id} key={item.id}>{label(item)}</option>)}</select></label>
      <label>Önceki alım <select value={baseline} onChange={(event) => { setBaseline(event.target.value); setConfirmed(false); }} required>
        <option value="">Kayıt seçin</option>{baselines.map((item) => <option value={item.id} key={item.id}>{label(item)}</option>)}
      </select></label>
      <label>Yeni alım nakliyesi (TL, KDV hariç) <input name="freight" min="0" step="0.01" type="number" required /></label>
      <label><input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} /> Alımları ve nakliyeyi doğruladım</label>
      <Action primary type="submit" disabled={busy || !purchase || !baseline || !confirmed}>Karşılaştırmayı kaydet</Action>
    </form>}
    {error && <p role="alert">{error}</p>}
  </Panel>;
}

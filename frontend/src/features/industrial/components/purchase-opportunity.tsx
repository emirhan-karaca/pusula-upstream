"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useIndustrial } from "../context";
import type { Workspace } from "../domain";
import { money, num, qty } from "../format";
import { marketOpportunity, opportunityWorkspace, previousPurchase, purchaseSaving, verifiedPurchase } from "../purchase-opportunity";
import { opportunityHref } from "../navigation";
import { primaryMaterial, supplier } from "../selectors";
import { Action, Badge, Go, Grid, Modal, Panel } from "./ui";

function PurchaseResult({ w, purchase }: { w: Workspace; purchase: NonNullable<ReturnType<typeof verifiedPurchase>> }) {
  const comparison = purchase.comparison!;
  const difference = purchaseSaving(purchase);
  const baseline = comparison.baselineUnitPrice * purchase.quantity;
  return (
    <Panel className="ix-opportunity">
      <Badge tone={difference > 0 ? "green" : "neutral"}>Onaylı alım · {purchase.source}</Badge>
      <h2>{difference > 0 ? money(difference, 2) + " gerçekleşen tasarruf"
        : difference < 0 ? money(-difference, 2) + " ek maliyet" : "Önceki maliyetle aynı"}</h2>
      <p>{supplier(w, purchase.supplierId)} · {qty(purchase.quantity)} adet · {primaryMaterial(w).sku}</p>
      <Grid items={[
        ["Önceki fiyattan aynı miktar", money(baseline, 2)],
        ["Yeni alım · nakliye dahil", money(purchase.total, 2)],
        ["KDV hariç maliyet değişimi", num((purchase.total / baseline - 1) * 100, 2) + "%"],
      ]} />
      <small>Dayanak: {comparison.baselineId} numaralı önceki faturanın birim fiyatı ve onayladığınız alım kaydı.</small>
    </Panel>
  );
}

export function Opportunity({ w }: { w: Workspace }) {
  const { run, busy } = useIndustrial();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const scoped = opportunityWorkspace(w);
  const actual = scoped && verifiedPurchase(scoped);
  if (scoped && actual) return <PurchaseResult w={scoped} purchase={actual} />;
  const opportunity = marketOpportunity(w);
  if (!opportunity) return null;
  const { material } = opportunity;
  const ordered = scoped?.order && scoped.order.status !== "draft";
  const completed = scoped?.rfq.status === "completed" && !!scoped.decision.ranking.length;
  const candidates = opportunity.suppliers.map((id) => supplier(w, id)).sort((a, b) => a.localeCompare(b, "tr"));
  return (
    <Panel className="ix-opportunity">
      <Badge tone="blue">Alım fırsatı · {material.sku}</Badge>
      <h2>{material.category} için daha uygun alım koşulları olabilir</h2>
      <p>İki alternatif tedarikçiden güncel fiyat, teslim süresi, teknik uygunluk ve ödeme koşullarını öğrenebilirsiniz.</p>
      {ordered ? <Link className="ix-button primary" href={opportunityHref("documents")}>İlk alımı kaydet</Link>
        : completed ? <Link className="ix-button primary" href={opportunityHref("offers")}>Fırsat teklifini incele</Link>
        : scoped ? <Link className="ix-button primary" href={opportunityHref("sourcing")}>Fırsat görüşmelerini izle</Link>
        : <Action primary disabled={busy} onClick={() => setOpen(true)}>İki alternatifi incele</Action>}
      {open && (
        <Modal title="İki alternatif tedarikçi" label="ALIM FIRSATI" onClose={() => { if (!busy) setOpen(false); }}>
          <p>{material.name} · {qty(w.rfq.quantity)} adet</p>
          <ul className="ix-list ix-opportunity-suppliers">
            {candidates.map((candidate) => <li key={candidate}>{candidate}</li>)}
          </ul>
          <p>Pusula bu iki firmadan güncel teklif isteyecek. Ticari taahhüt ve belge paylaşımı için kararı size bırakacak.</p>
          <div className="ix-actions">
            <Action disabled={busy} onClick={() => setOpen(false)}>Vazgeç</Action>
            <Action primary disabled={busy} onClick={async () => {
              if (await run({ type: "demo-start-opportunity" })) {
                setOpen(false);
                router.push(opportunityHref("sourcing"));
              }
            }}>İki firmayla görüşmeyi başlat</Action>
          </div>
        </Modal>
      )}
    </Panel>
  );
}

export function PurchaseCapture({ w }: { w: Workspace }) {
  const { run, busy } = useIndustrial();
  const [capture, setCapture] = useState<"invoice" | "voice" | null>(null);
  const [checked, setChecked] = useState(false);
  const order = w.order;
  const previous = previousPurchase(w);
  const actual = verifiedPurchase(w);
  if (actual) return <PurchaseResult w={w} purchase={actual} />;
  if (!order || order.status === "draft" || !previous) return null;
  const material = primaryMaterial(w);
  const reference = order.id;
  const vendor = supplier(w, order.supplierId);
  const sourceText = qty(order.quantity) + " adet " + material.sku + " için " + money(order.unitPrice, 2)
    + "/adet, nakliye " + money(order.freight, 2) + ".";

  function open(source: "invoice" | "voice") {
    setChecked(false);
    setCapture(source);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!capture || !checked || busy) return;
    const fields = new FormData(event.currentTarget);
    const price = (name: string) => Math.round(Number(fields.get(name)) * 100);
    const ok = await run({
      type: "demo-record-purchase", orderId: reference, capture,
      quantity: Number(fields.get("quantity")), unitPrice: price("price"), freight: price("freight"),
    });
    if (ok) setCapture(null);
  }

  return (
    <>
      <Panel className="ix-opportunity">
        <h2>İlk alımı kaydedin</h2>
        <p>{vendor} · {material.name}. Alım bilgilerini doğruladığınızda önceki birim fiyatla karşılaştıracağız.</p>
        <div className="ix-actions">
          <Action primary onClick={() => open("invoice")}>Örnek fatura ile kaydet</Action>
          <Action onClick={() => open("voice")}>Örnek ses ile kaydet</Action>
        </div>
      </Panel>
      {capture && (
        <Modal title={capture === "invoice" ? "Fatura bilgilerini doğrulayın" : "Ses kaydından çıkan bilgileri doğrulayın"}
          label="SENTETİK ALIM ÖRNEĞİ" onClose={() => { if (!busy) setCapture(null); }}>
          <p>{vendor} · {material.name} · {reference}</p>
          {capture === "voice" ? <blockquote>{sourceText}</blockquote> : <p>Örnek fatura satırı · {sourceText}</p>}
          <form className="ix-access-form" onSubmit={submit}>
            <label>Alınan miktar (adet)<input name="quantity" type="number" min="1" max={order.quantity} step="1" defaultValue={order.quantity} required /></label>
            <label>Birim fiyat (TL, KDV hariç)<input name="price" type="number" min="0.01" step="0.01" defaultValue={order.unitPrice / 100} required /></label>
            <label>Nakliye (TL, KDV hariç)<input name="freight" type="number" min="0" step="0.01" defaultValue={order.freight / 100} required /></label>
            <label><input type="checkbox" checked={checked} onChange={(event) => setChecked(event.target.checked)} /> Alım bilgilerini kontrol ettim</label>
            <Action primary type="submit" disabled={!checked || busy}>Alımı onayla ve tasarrufu hesapla</Action>
          </form>
        </Modal>
      )}
    </>
  );
}

"use client";
import { useEffect } from "react";
import { useIndustrial } from "../context";
import type { Quote, Workspace } from "../domain";
import { money, qty, shortDate } from "../format";
import { primaryMaterial, supplier } from "../selectors";
import { Badge, Grid, Modal } from "./ui";

export function Evidence({ w, q, onClose }: { w: Workspace; q: Quote; onClose: () => void }) {
  const { visit } = useIndustrial();
  useEffect(() => {
    visit("evidence");
  }, [visit]);
  return (
    <Modal drawer title={supplier(w, q.supplierId)} label="KAYNAK TEKLİF" onClose={onClose}>
      <Badge tone="blue">{q.source}</Badge>
      <div className="ix-paper">
        <div className="ix-label">{q.reference}</div>
        <h2>{primaryMaterial(w).name}</h2>
        <p>
          {qty(q.available)} adet · {money(q.price, 2)} / adet
        </p>
        <p>
          {q.payment} · {shortDate(q.deliveryDate, true)}
        </p>
      </div>
      <div className="ix-label">ÇIKARILAN BİLGİLER</div>
      <Grid
        items={[
          ["Birim fiyat", money(q.price, 2)],
          ["Nakliye", money(q.freight)],
          ["Stok", qty(q.available) + " adet"],
          ["Teknik uyum", q.technical === null ? "Teyit bekliyor" : q.technical ? "Uygun" : "Uygun değil"],
          [
            w.rfq.requiredCertificate,
            q.certified === null ? "Belirtilmedi" : q.certified ? "Teyit edildi" : "Yok",
          ],
          ["Garanti", q.warranty],
          ["İade", q.returns],
          ["Ödeme", q.payment],
        ]}
      />
    </Modal>
  );
}

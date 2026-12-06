"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { useIndustrial } from "../context";
import type { Workspace } from "../domain";
import { qty, shortDate } from "../format";
import { href } from "../navigation";
import { primaryMaterial } from "../selectors";
import { Action, Modal } from "./ui";

export function AuthorityScope() {
  return (
    <div className="ix-split scope">
      <div>
        <strong>İzin verilen</strong>
        <p>
          Stok ve fiyat sormak
          <br />
          Teknik uyumu teyit etmek
          <br />
          Ticari koşulları toplamak
          <br />
          Eksik bilgiyi takip etmek
        </p>
      </div>
      <div>
        <strong>Yetki dışında</strong>
        <p>
          Sipariş veya rezervasyon
          <br />
          Fiyat ve hacim taahhüdü
          <br />
          Teknik çizim veya NDA paylaşımı
          <br />
          Özel fiyat geçmişini paylaşmak
        </p>
      </div>
    </div>
  );
}
export function Authorize({
  w,
  label = "Görüşmeleri onayla",
  primary = true,
}: {
  w: Workspace;
  label?: string;
  primary?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const { run, busy, mode } = useIndustrial();
  const router = useRouter();
  return (
    <>
      <Action primary={primary} onClick={() => setOpen(true)}>
        {label}
      </Action>
      {open && (
        <Modal
          label={"YETKİ TALEBİ · " + w.rfq.id}
          title="Alternatif tedarikçilerle ön görüşme başlatılsın mı?"
          onClose={() => setOpen(false)}
        >
          <p>
            {primaryMaterial(w).name} · {qty(w.rfq.quantity)} adet · en geç {shortDate(w.rfq.deadline)}.{" "}
            {w.rfq.candidates.length} tedarikçiden bilgi toplanacak.
          </p>
          <AuthorityScope />
          {mode === "mock" && <p className="ix-notice">Bu kampanya sentetik tedarikçilerle simüle edilir.</p>}
          <div className="ix-actions">
            <Action onClick={() => setOpen(false)}>Vazgeç</Action>
            <Action
              primary
              disabled={busy}
              onClick={async () => {
                if (await run({ type: "authorize", rfqId: w.rfq.id })) {
                  setOpen(false);
                  router.push(href("sourcing"));
                }
              }}
            >
              Onayla ve görüşmeleri başlat
            </Action>
          </div>
        </Modal>
      )}
    </>
  );
}

"use client";

import { useState } from "react";
import { useCampaignAgent, type Operations } from "../campaign-agent";
import { qty, shortDate } from "../format";
import { OutreachApproval } from "./outreach-approval";
import { Action, Modal } from "./ui";

export function CampaignScope({ outreach }: { outreach: boolean }) {
  return <div className="ix-approval-scope">
    <div><b>İzin verilen</b><ul>
      {outreach ? <><li>Stok ve fiyat sormak</li><li>Teknik uyumu teyit etmek</li><li>Ticari koşulları ve eksik bilgileri toplamak</li></>
        : <><li>Sentetik dizini incelemek</li><li>Malzeme, teknik özellik ve belge gereksinimini eşleştirmek</li></>}
    </ul></div>
    <div><b>İzin verilmeyen</b><ul>
      {!outreach && <li>Tedarikçiye mesaj göndermek</li>}
      <li>Sipariş veya rezervasyon oluşturmak</li><li>Fiyat veya hacim taahhüdü vermek</li>
      <li>Teknik çizim, NDA veya fiyat geçmişi paylaşmak</li>
    </ul></div>
  </div>;
}

export function approvalStep(value?: Operations) {
  if (!value?.campaign.canManage) return null;
  const status = value.campaign.status;
  if (status === "approved") return "start";
  if (status === "awaiting_approval") return "discover";
  if (status === "reapproval_required") {
    return value.scope === "discovery" && value.directory.some(c => c.contact_eligible && c.revision === value.campaign.revision) ? "contact" : "discover";
  }
  return null;
}

export function CampaignApproval({ primary = true, label }: { primary?: boolean; label?: string }) {
  const { value, busy, error, command, reload } = useCampaignAgent();
  const [open, setOpen] = useState(false);
  const step = approvalStep(value);
  if (!value || !step) return null;
  const { campaign, decision, directory } = value;
  const p = campaign.parameters;
  const isOutreach = step === "contact" || (step === "start" && value.scope === "outreach");
  const title = step === "contact" ? "Alternatif tedarikçilerle ön görüşme başlatılsın mı?"
    : step === "start" ? "Onaylanan görev başlatılsın mı?" : "Alternatif tedarikçiler belirlensin mi?";
  const close = () => { if (!busy) setOpen(false); };
  const count = step === "contact" ? directory.filter(row => row.contact_eligible).length
    : step === "start" && isOutreach ? p.recipients.length : p.suppliers.length;
  return <>
    <Action primary={primary} disabled={busy} onClick={() => setOpen(true)}>
      {label ?? (step === "contact" ? "Görüşme kapsamını onayla" : step === "start" ? "Görevi başlat" : "Alternatif tedarikçileri belirle")}
    </Action>
    {open && <Modal title={title} label={"YETKİ TALEBİ · " + campaign.id} onClose={close}>
      <p>{decision.sku} · {qty(Number(p.quantity))} {decision.unit} · en geç {shortDate(p.deadline, true)} · {count} {isOutreach ? "seçilebilir tedarikçi" : "kampanya adayı"}</p>
      <CampaignScope outreach={isOutreach} />
      <p>İletişim sentetik kanalda yürütülür. {isOutreach ? "Gerçek kişilere mesaj gönderilmez." : "Görüşmeler için keşif tamamlandıktan sonra ayrı onay istenir."}</p>
      {error && <p role="alert">{error} <Action onClick={reload}>Güncel kapsamı al</Action></p>}
      {step === "contact" ? <OutreachApproval key={campaign.revision} rows={directory} busy={busy} onCancel={close} approve={scope => {
        void command(scope, true).then(ok => { if (ok) setOpen(false); });
      }} /> : <div className="ix-actions">
        <Action onClick={close} disabled={busy}>Vazgeç</Action>
        <Action primary disabled={busy} onClick={() => {
          void command({action: step === "start" ? "start" : "approve_discovery"}, step === "discover")
            .then(ok => { if (ok) setOpen(false); });
        }}>{step === "start" ? "Başlat" : "Keşfi onayla ve başlat"}</Action>
      </div>}
    </Modal>}
  </>;
}

"use client";

import { motion } from "motion/react";

import { formatCurrency, formatDecimal } from "@/lib/format";
import type { InvoiceRecord } from "@/lib/types";
import { cn } from "@/lib/utils";

export function InvoicePreview({
  invoice,
  scanning = false,
}: {
  invoice: InvoiceRecord;
  scanning?: boolean;
}) {
  return (
    <div className="relative rotate-[-0.4deg] overflow-hidden rounded-md border border-line bg-white p-5 font-mono text-[0.68rem] text-[#2b302d] shadow-[0_18px_40px_rgba(20,32,27,.1)]">
      {scanning ? (
        <motion.div
          className="pointer-events-none absolute right-0 left-0 z-10 h-[3px] bg-[var(--lime)] shadow-[0_0_18px_4px_rgba(190,225,110,.55)]"
          initial={{ top: "2%" }}
          animate={{ top: "96%" }}
          transition={{ duration: 1.45, repeat: Infinity, repeatType: "reverse", ease: "easeInOut" }}
        />
      ) : null}
      <div className="flex justify-between gap-3 border-b border-[#222] pb-2.5">
        <div>
          <div className="text-[0.76rem] font-semibold">BOĞAZ GIDA DAĞITIM LTD. ŞTİ.</div>
          <div className="mt-1 text-[#777]">VKN ■■■■■■4812</div>
          <div className="text-[#777]">Tel ■■■ ■■■ 1290</div>
        </div>
        <div className="text-right">
          <div>e-FATURA</div>
          <div className="text-[#777]">{invoice.invoiceNumber}</div>
          <div className="text-[#777]">{invoice.date}</div>
        </div>
      </div>
      <div className="my-2.5 text-[#777]">SAYIN: DEFNE KAFE & PASTANE · KADIKÖY</div>
      <div className="grid grid-cols-[1fr_36px_66px_72px] gap-1.5 border-b border-[#ccc] px-1.5 py-1 text-[#777]">
        <span>MAL/HİZMET</span>
        <span>MİK</span>
        <span>B.FİYAT</span>
        <span className="text-right">TUTAR</span>
      </div>
      {invoice.lines.map((line, index) => (
        <div
          key={line.id}
          className={cn(
            "grid grid-cols-[1fr_36px_66px_72px] gap-1.5 px-1.5 py-2",
            scanning && index === 0 && "bg-opportunity-soft/70",
          )}
        >
          <span>{line.rawName}</span>
          <span>{line.quantity}</span>
          <span>{line.unitPrice == null ? "—" : formatDecimal(line.unitPrice)}</span>
          <span className="text-right">{line.total == null ? "—" : formatDecimal(line.total)}</span>
        </div>
      ))}
      <div className="mt-1.5 flex flex-col items-end gap-0.5 border-t border-[#ccc] pt-2">
        <span>ARA TOPLAM 4.740,00</span>
        <span>KDV %1 47,40</span>
        <span className="font-semibold">TOPLAM {invoice.total == null ? "—" : formatCurrency(invoice.total)}</span>
      </div>
      <div className="mt-3 text-[#999]">IBAN TR■■ ■■■■ ■■■■ ■■■■ 0291</div>
      <div className="mt-2 text-[0.58rem] text-[#b0a99a]">SENTETİK DEMO BELGESİ</div>
    </div>
  );
}

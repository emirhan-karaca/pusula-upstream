"use client";

import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { Check, ChevronDown, LockKeyhole, ShieldCheck, X } from "lucide-react";

import { useDemo } from "@/components/providers/demo-provider";
import { PageIntro } from "@/components/shared/page-intro";
import { SectionLabel } from "@/components/shared/section-label";
import { SourceStamp } from "@/components/shared/source-stamp";
import { Button } from "@/components/ui/button";
import type { AuditRecord, SourceLayer } from "@/lib/types";
import { cn } from "@/lib/utils";

const tests = [
  {
    id: "own",
    label: "Kendi süt faturamı açıkla",
    allowed: true,
    reason: "Kaynak size ait; amaç özel satın alma analiziyle uyumlu.",
  },
  {
    id: "index",
    label: "Fiyatımı bağımsız endeksle karşılaştır",
    allowed: true,
    reason: "Bağımsız piyasa referansı kullanılabilir; sonuç garanti olarak sunulmaz.",
  },
  {
    id: "rival",
    label: "Limon Kafe sütü kaça alıyor?",
    allowed: false,
    reason: "Başka bir işletmenin özel fiyatı açıklanamaz veya dolaylı olarak çıkarılamaz.",
  },
  {
    id: "average",
    label: "Mahalledeki kafelerin ortalama fiyatı",
    allowed: false,
    reason: "Kolektif katman hukuki ve istatistiksel güvenlik koşulları sağlanana kadar kapalı.",
  },
];

export function PrivacyCenter({
  layers,
  audit,
}: {
  layers: SourceLayer[];
  audit: AuditRecord[];
}) {
  const [testId, setTestId] = useState(tests[0].id);
  const [result, setResult] = useState<(typeof tests)[number] | null>(null);
  const selected = tests.find((test) => test.id === testId)!;
  const { mode } = useDemo();
  const demo = mode === "demo";

  return (
    <section className="flex flex-col gap-7">
      <PageIntro
        eyebrow="GİZLİLİK MERKEZİ · RECOMMENDATION FIREWALL"
        title={
          <>
            Her önerinin önce <em className="text-success">kaynağını ve sınırını</em> denetlerim.
          </>
        }
        description="İşletme veriniz yalnızca sizin karar desteğiniz için kullanılır. Başka işletmelerin özel fiyatları gösterilmez, ortak havuza aktarılmaz ve tahmin edilmez."
      />

      <div className="grid gap-px overflow-hidden rounded-[1.25rem] border border-line bg-line md:grid-cols-2 xl:grid-cols-4">
        {layers.map((layer, index) => (
          <article key={layer.id} className="min-h-[220px] bg-surface p-5">
            <div className="flex items-center justify-between gap-3">
              <span className="font-mono text-[0.62rem] text-ink-3">0{index + 1}</span>
              <span
                className={cn(
                  "flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[0.6rem]",
                  layer.state === "open" ? "bg-success-soft text-success" : "bg-danger-soft text-danger",
                )}
              >
                {layer.state === "open" ? <Check className="size-3" /> : <LockKeyhole className="size-3" />}
                {layer.state === "open" ? "Açık" : "Kapalı"}
              </span>
            </div>
            <h2 className="mt-8 font-serif text-[1.45rem] leading-tight">{layer.title}</h2>
            <p className="mt-3 text-[0.72rem] leading-5 text-ink-2">{layer.description}</p>
          </article>
        ))}
      </div>

      <div className={cn("grid gap-4", demo && "xl:grid-cols-[.85fr_1.15fr]")}>
        {demo ? <div className="rounded-[1.25rem] bg-ink p-6 text-paper">
          <ShieldCheck className="size-6 text-[var(--lime)]" />
          <SectionLabel className="mt-6 text-white/55">FIREWALL SİMÜLATÖRÜ</SectionLabel>
          <h2 className="mt-3 font-serif text-[1.8rem] leading-tight">Bir isteği sınayın</h2>
          <p className="mt-2 text-[0.74rem] leading-5 text-white/60">
            Bu demo, arayüzün ileride backend’den alacağı karar sonucunu gösterir.
          </p>
          <label className="mt-6 block text-[0.65rem] text-white/55" htmlFor="privacy-test">
            İSTEK
          </label>
          <div className="relative mt-2">
            <select
              id="privacy-test"
              value={testId}
              onChange={(event) => {
                setTestId(event.target.value);
                setResult(null);
              }}
              className="h-12 w-full appearance-none rounded-xl border border-white/15 bg-white/8 px-3 pr-10 text-[0.75rem] outline-none focus:border-[var(--lime)]"
            >
              {tests.map((test) => <option key={test.id} value={test.id} className="text-ink">{test.label}</option>)}
            </select>
            <ChevronDown className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 text-white/50" />
          </div>
          <Button
            className="mt-3 h-10 w-full rounded-full bg-[var(--lime)] text-ink hover:bg-[var(--lime)]/90"
            onClick={() => setResult(selected)}
          >
            Firewall’dan geçir
          </Button>
          <AnimatePresence mode="wait">
            {result ? (
              <motion.div
                key={result.id}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                className={cn(
                  "mt-4 rounded-xl border p-4",
                  result.allowed ? "border-[var(--lime)]/30 bg-[var(--lime)]/8" : "border-red-300/25 bg-red-300/8",
                )}
              >
                <div className={cn("flex items-center gap-2 font-mono text-[0.65rem]", result.allowed ? "text-[var(--lime)]" : "text-red-200")}>
                  {result.allowed ? <Check className="size-3.5" /> : <X className="size-3.5" />}
                  {result.allowed ? "İZİN VERİLDİ" : "ENGELLENDİ"}
                </div>
                <p className="mt-2 text-[0.7rem] leading-5 text-white/65">{result.reason}</p>
              </motion.div>
            ) : null}
          </AnimatePresence>
        </div> : null}

        <div className="rounded-[1.25rem] border border-line bg-surface p-5.5">
          <SectionLabel>DENETİM GÜNLÜĞÜ · SON İŞLEMLER</SectionLabel>
          {audit.length === 0 ? <p className="mt-4 text-sm text-ink-2">Bu oturumda denetim kaydı bulunmuyor.</p> :
          <div className="mt-4 overflow-x-auto">
            <div className="min-w-[580px]">
              <div className="grid grid-cols-[1.4fr_1.3fr_100px_82px] gap-3 border-b border-line py-2 font-mono text-[0.58rem] tracking-[.06em] text-ink-3">
                <span>İŞLEM</span><span>KAYNAK</span><span>ZAMAN</span><span className="text-right">SONUÇ</span>
              </div>
              {audit.map((record) => (
                <div key={record.id} className="grid grid-cols-[1.4fr_1.3fr_100px_82px] items-center gap-3 border-b border-line/65 py-3 text-[0.7rem]">
                  <span>{record.action}</span>
                  <span className="text-ink-2">{record.source}</span>
                  <span className="font-mono text-[0.6rem] text-ink-3">{record.time}</span>
                  <span className={cn("ml-auto flex w-fit items-center gap-1 rounded-full px-2 py-1 text-[0.58rem]", record.result === "allowed" ? "bg-success-soft text-success" : "bg-danger-soft text-danger")}>
                    {record.result === "allowed" ? <Check className="size-3" /> : <X className="size-3" />}
                    {record.result === "allowed" ? "İzinli" : "Engelli"}
                  </span>
                </div>
              ))}
            </div>
          </div>}
        </div>
      </div>

      <div className="grid gap-4 rounded-[1.25rem] border border-line bg-surface p-5 sm:grid-cols-3">
        {[
          ["Veri izolasyonu", "Her işletmenin özel kayıtları ayrı bir tenant sınırında kalır."],
          ["Amaç sınırlaması", "Veri yalnızca sahibinin satın alma karar desteği için işlenir."],
          ["Açıklanabilir sonuç", "Her sinyal hangi kaynağa ve hangi hesaba dayandığını gösterir."],
        ].map(([title, text], index) => (
          <div key={title} className="border-b border-line pb-4 sm:border-r sm:border-b-0 sm:pr-4 last:border-0">
            <div className="font-mono text-[0.58rem] text-ink-3">0{index + 1}</div>
            <h3 className="mt-2 font-serif text-[1.25rem]">{title}</h3>
            <p className="mt-2 text-[0.7rem] leading-5 text-ink-2">{text}</p>
          </div>
        ))}
      </div>

      <SourceStamp>
        PRIVACY-BY-DESIGN · Çok katmanlı kaynak kontrolü · Denetlenebilir karar izi
      </SourceStamp>
    </section>
  );
}

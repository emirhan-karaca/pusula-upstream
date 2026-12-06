"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  CircleDot,
  Mic,
  Search,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import { useDemo } from "@/components/providers/demo-provider";
import { SectionLabel } from "@/components/shared/section-label";
import { SourceStamp } from "@/components/shared/source-stamp";
import { Button, buttonVariants } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { api } from "@/lib/api";
import { formatCurrency, formatDecimal, formatPercent } from "@/lib/format";
import type { OfferDraft, OpportunityDetail } from "@/types/domain";
import { cn } from "@/lib/utils";

const steps = ["Sinyal", "Tedarikçi", "Teklif", "Karşılaştır", "Tasarruf"];

export function OpportunityWorkspace(initialDetail: OpportunityDetail) {
  const [detail, setDetail] = useState(initialDetail);
  const { opportunity, suppliers, offers, unit, comparison } = detail;
  const [step, setStep] = useState(0);
  const [selectedSuppliers, setSelectedSuppliers] = useState(() =>
    new Set(suppliers.slice(0, 2).map((supplier) => supplier.id)),
  );
  const [voiceStage, setVoiceStage] = useState<"idle" | "listening" | "processing" | "ready">(
    "idle",
  );
  const [draft, setDraft] = useState<OfferDraft | null>(null);
  const [offerSaving, setOfferSaving] = useState(false);
  const audioRef = useRef<HTMLInputElement>(null);
  const { isBusy, markDemoStep, runVoiceOffer, showToast } = useDemo();

  const recommended = offers.find((offer) => offer.id === comparison.recommendedOfferId);
  const current = offers.find((offer) => offer.isCurrent);
  const monthlySaving = comparison.potentialSavingMonthly;
  const annualSaving = comparison.potentialSavingYearly;
  const totals = new Map(comparison.totals.map((row) => [row.offerId, row]));
  const hasAlternateOffer = offers.some((offer) => !offer.isCurrent);

  const goTo = (next: number) => {
    setStep(next);
    if (next === 1) markDemoStep(3);
    if (next === 3 && hasAlternateOffer) markDemoStep(6);
    if (next === 4 && monthlySaving !== undefined) markDemoStep(7);
  };
  const goNext = () => goTo(Math.min(steps.length - 1, step + 1));

  const toggleSupplier = (id: string) => {
    setSelectedSuppliers((currentSet) => {
      const next = new Set(currentSet);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const analyzeVoiceOffer = async (file?: File) => {
    if (isBusy || offerSaving) return;
    setDraft(null);
    setVoiceStage("listening");
    const result: { offer?: OfferDraft } = {};
    try {
      await runVoiceOffer(opportunity.id, (event) => {
        if (event.event === "stream.started") markDemoStep(4);
        if (event.event === "progress") setVoiceStage("processing");
        if (event.event === "review.required" && event.data.offer) result.offer = event.data.offer;
      }, file);
      if (!result.offer) throw new Error("İncelenecek teklif taslağı alınamadı.");
      setDraft(result.offer);
      setVoiceStage("ready");
      markDemoStep(5);
    } catch (error) {
      setVoiceStage("idle");
      showToast(error instanceof Error ? error.message : "Sesli teklif işlenemedi.");
    }
  };

  const approveOffer = async () => {
    if (!draft || offerSaving) return;
    setOfferSaving(true);
    try {
      const saved = await api.opportunities.saveOffer(opportunity.id, { id: draft.id, offer: draft.offer });
      setDetail(saved);
      setDraft(null);
      setVoiceStage("idle");
      setStep(3);
      markDemoStep(6);
      showToast("Teklif kaydedildi");
    } catch (error) {
      showToast(error instanceof Error ? error.message : "Teklif kaydedilemedi.");
    } finally {
      setOfferSaving(false);
    }
  };

  return (
    <section className="flex flex-col gap-5">
      <Link
        href="/opportunities"
        className="flex w-fit items-center gap-1.5 text-[0.74rem] text-ink-2 hover:text-ink"
      >
        <ArrowLeft className="size-3.5" /> Fırsatlara dön
      </Link>

      <header className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <SectionLabel>FIRSAT ÇALIŞMA ALANI · {opportunity.state}</SectionLabel>
          <h1 className="mt-2 font-serif text-[2.25rem] leading-none sm:text-[2.8rem]">
            {opportunity.productName}
          </h1>
          <p className="mt-2 text-[0.76rem] text-ink-2">{opportunity.specification}</p>
        </div>
        <div className="rounded-full bg-opportunity-soft px-4 py-2 font-mono text-[0.7rem] text-opportunity">
          {formatPercent(opportunity.deviationPercent)} referans sapması
        </div>
      </header>

      <div className="overflow-x-auto rounded-[1.1rem] border border-line bg-surface px-3 py-2.5">
        <div className="flex min-w-[650px] items-center">
          {steps.map((label, index) => (
            <button
              key={label}
              type="button"
              onClick={() => goTo(index)}
              disabled={isBusy || offerSaving}
              className="group flex flex-1 items-center gap-2 text-left"
            >
              <span
                className={cn(
                  "grid size-7 shrink-0 place-items-center rounded-full border text-[0.66rem] transition-colors",
                  index < step && "border-success bg-success text-white",
                  index === step && "border-ink bg-ink text-paper",
                  index > step && "border-line bg-paper text-ink-3",
                )}
              >
                {index < step ? <Check className="size-3.5" /> : index + 1}
              </span>
              <span className={cn("text-[0.68rem]", index === step ? "text-ink" : "text-ink-3")}>
                {label}
              </span>
              {index < steps.length - 1 ? <span className="h-px flex-1 bg-line" /> : null}
            </button>
          ))}
        </div>
      </div>

      <Progress value={((step + 1) / steps.length) * 100} className="h-1 bg-line" />

      <AnimatePresence mode="wait">
        <motion.div
          key={step}
          initial={{ opacity: 0, x: 10 }}
          animate={{ opacity: 1, x: 0 }}
          exit={{ opacity: 0, x: -8 }}
          transition={{ duration: 0.24 }}
          className="min-h-[480px]"
        >
          {step === 0 ? (
            <div className="grid gap-4 lg:grid-cols-[1.2fr_.8fr]">
              <div className="rounded-[1.3rem] border border-line bg-surface p-6">
                <SectionLabel>01 · NEDEN BU SİNYALİ GÖRÜYORSUNUZ?</SectionLabel>
                <h2 className="mt-4 max-w-2xl font-serif text-[1.8rem] leading-[1.1]">
                  Sizin fiyatınız piyasa referansından daha hızlı yükseldi.
                </h2>
                <p className="mt-4 text-[0.84rem] leading-6 text-ink-2">
                  {opportunity.explanation}
                </p>
                <div className="mt-6 grid overflow-hidden rounded-xl border border-line bg-line sm:grid-cols-3 sm:gap-px">
                  {[
                    ["Kasım fiyatınız", `${formatDecimal(opportunity.currentPrice)} TL/${unit}`],
                    ["Beklenen referans", `${formatDecimal(opportunity.expectedPrice)} TL/${unit}`],
                    ["Aylık sapma", `≈ ${formatCurrency(opportunity.deviationAmount)}`],
                  ].map(([label, value]) => (
                    <div key={label} className="bg-paper p-4">
                      <div className="text-[0.65rem] text-ink-3">{label}</div>
                      <div className="mt-1.5 font-serif text-[1.5rem]">{value}</div>
                    </div>
                  ))}
                </div>
              </div>
              <aside className="rounded-[1.3rem] bg-ink p-6 text-paper">
                <ShieldCheck className="size-6 text-[var(--lime)]" />
                <SectionLabel className="mt-6 text-white/55">NE ANLAMA GELMEZ?</SectionLabel>
                <ul className="mt-4 space-y-4 text-[0.78rem] leading-5 text-white/72">
                  <li>Bu rakam kesin tasarruf değildir.</li>
                  <li>Tedarikçinin haksız fiyat verdiği anlamına gelmez.</li>
                  <li>Başka işletmelerin özel fiyatı kullanılmamıştır.</li>
                </ul>
                <SourceStamp className="mt-8 border-white/15 bg-white/7 text-white/65">
                  Kendi veriniz + bağımsız sentetik endeks
                </SourceStamp>
              </aside>
            </div>
          ) : null}

          {step === 1 ? (
            <div className="rounded-[1.3rem] border border-line bg-surface p-5.5">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <SectionLabel>02 · BAĞIMSIZ TEDARİKÇİ KEŞFİ</SectionLabel>
                  <h2 className="mt-3 font-serif text-[1.9rem]">Karşılaştırmaya uygun adaylar</h2>
                  <p className="mt-2 max-w-2xl text-[0.78rem] leading-5 text-ink-2">
                    Kategori ve bölge uyumuna göre listelenir. Fiyat tahmin edilmez ve
                    sizin adınıza iletişim kurulmaz.
                  </p>
                </div>
                <span className="flex items-center gap-2 rounded-full bg-success-soft px-3 py-2 text-[0.68rem] text-success">
                  <Search className="size-3.5" /> {suppliers.length} aday bulundu
                </span>
              </div>
              <div className="mt-5 grid gap-2 sm:grid-cols-2">
                {suppliers.map((supplier) => {
                  const selected = selectedSuppliers.has(supplier.id);
                  return (
                    <button
                      key={supplier.id}
                      type="button"
                      onClick={() => toggleSupplier(supplier.id)}
                      className={cn(
                        "rounded-xl border p-4 text-left transition-colors",
                        selected
                          ? "border-success bg-success-soft/55"
                          : "border-line bg-paper hover:border-line-strong",
                      )}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div className="text-[0.84rem] font-semibold">{supplier.name}</div>
                        <span
                          className={cn(
                            "grid size-5 place-items-center rounded-full border",
                            selected ? "border-success bg-success text-white" : "border-line-strong",
                          )}
                        >
                          {selected ? <Check className="size-3" /> : null}
                        </span>
                      </div>
                      <p className="mt-2 text-[0.7rem] text-ink-2">{supplier.category}</p>
                      <p className="mt-1 text-[0.7rem] text-ink-2">{supplier.region}</p>
                      <p className="mt-3 font-mono text-[0.59rem] text-success">{supplier.fit}</p>
                      <p className="mt-1 font-mono text-[0.55rem] text-ink-3">{supplier.source}</p>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : null}

          {step === 2 ? (
            <div className="grid gap-4 lg:grid-cols-[.8fr_1.2fr]">
              <div className="flex min-h-[430px] flex-col items-center justify-center rounded-[1.3rem] bg-ink p-6 text-center text-paper">
                <SectionLabel className="text-white/55">03 · SESLE TEKLİF EKLE</SectionLabel>
                <button
                  type="button"
                  onClick={() => void analyzeVoiceOffer()}
                  disabled={isBusy || offerSaving}
                  aria-label="Örnek sesli teklifi işle"
                  className={cn(
                    "relative my-8 grid size-24 place-items-center rounded-full transition-transform",
                    voiceStage === "listening" ? "bg-danger" : "bg-[var(--lime)] text-ink hover:scale-105",
                  )}
                >
                  {voiceStage === "listening" ? (
                    <span className="absolute inset-0 animate-ping rounded-full border border-danger" />
                  ) : null}
                  {voiceStage === "processing" ? (
                    <Sparkles className="size-8 animate-pulse" />
                  ) : (
                    <Mic className="size-8" />
                  )}
                </button>
                <div className="font-serif text-[1.45rem]">
                  {voiceStage === "idle" && "Örnek sesli teklifi deneyin"}
                  {voiceStage === "listening" && "Ses alınıyor…"}
                  {voiceStage === "processing" && "Teklifi yapılandırıyorum…"}
                  {voiceStage === "ready" && "Teklif hazır"}
                </div>
                {draft ? (
                  <p className="mt-3 max-w-sm text-[0.75rem] leading-5 text-white/60">
                    {draft.transcript}
                  </p>
                ) : null}
                <button
                  type="button"
                  disabled={isBusy || offerSaving}
                  onClick={() => audioRef.current?.click()}
                  className="mt-4 text-[0.75rem] underline underline-offset-4"
                >
                  WAV dosyası seç
                </button>
                <input
                  ref={audioRef}
                  aria-label="Sesli teklif dosyası"
                  type="file"
                  accept=".wav,audio/wav"
                  className="sr-only"
                  onChange={(event) => {
                    const file = event.currentTarget.files?.[0];
                    if (file) void analyzeVoiceOffer(file);
                  }}
                />
              </div>
              <div className="rounded-[1.3rem] border border-line bg-surface p-5.5">
                <SectionLabel>AI TARAFINDAN YAPILANDIRILAN TEKLİF</SectionLabel>
                {draft ? (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="mt-5 space-y-0"
                  >
                    {[
                      ["Tedarikçi", draft.offer.supplier],
                      ["Birim fiyat", `${formatDecimal(draft.offer.unitPrice)} TL/${unit}`],
                      ["Asgari sipariş", `${draft.offer.minimumOrder} ${unit}`],
                      ["Nakliye", draft.offer.shipping ? formatCurrency(draft.offer.shipping) : "Dahil"],
                      ["Ödeme", draft.offer.payment],
                    ].map(([label, value]) => (
                      <div
                        key={label}
                        className="flex items-center justify-between gap-3 border-b border-line py-3 text-[0.78rem]"
                      >
                        <span className="text-ink-2">{label}</span>
                        <span className="font-medium">{value}</span>
                      </div>
                    ))}
                    <div className="mt-5 flex items-center gap-2 rounded-xl bg-success-soft p-3 text-[0.72rem] text-success">
                      <CheckCircle2 className="size-4" /> 5 alan çıkarıldı · doğrulama bekliyor
                    </div>
                    <Button
                      className="mt-4 h-10 rounded-full px-5"
                      disabled={offerSaving}
                      onClick={() => void approveOffer()}
                    >
                      Onayla ve karşılaştır <ArrowRight className="size-3.5" />
                    </Button>
                  </motion.div>
                ) : (
                  <div className="mt-5 grid min-h-[330px] place-items-center rounded-xl border-2 border-dashed border-line p-6 text-center">
                    <div>
                      <CircleDot className="mx-auto size-6 text-ink-3" />
                      <p className="mt-3 text-[0.78rem] text-ink-2">
                        Sesli teklif işlendiğinde alanlar burada görünür.
                      </p>
                    </div>
                  </div>
                )}
              </div>
            </div>
          ) : null}

          {step === 3 ? (
            <div className="rounded-[1.3rem] border border-line bg-surface p-5.5">
              <SectionLabel>04 · TOPLAM MALİYET KARŞILAŞTIRMASI</SectionLabel>
              <h2 className="mt-3 font-serif text-[1.9rem]">Ucuz görünen her teklif uygun değil.</h2>
              <p className="mt-2 text-[0.78rem] text-ink-2">
                Aylık {comparison.monthlyQuantity} {unit} ihtiyacınız için sipariş alt sınırı, nakliye ve ödeme koşulları.
              </p>
              <div className="mt-5 overflow-x-auto">
                <div className="min-w-[680px]">
                  <div className="grid grid-cols-[1.25fr_.8fr_.8fr_.8fr_1fr] gap-3 border-b border-line px-3 py-2 font-mono text-[0.6rem] tracking-[.06em] text-ink-3">
                    <span>SEÇENEK</span><span>BİRİM FİYAT</span><span>ASGARİ</span><span>ÖDEME</span><span className="text-right">AYLIK TOPLAM</span>
                  </div>
                  {offers.map((offer) => (
                    <div
                      key={offer.id}
                      className={cn(
                        "mt-2 grid grid-cols-[1.25fr_.8fr_.8fr_.8fr_1fr] items-center gap-3 rounded-xl border px-3 py-4 text-[0.76rem]",
                        offer.isRecommended ? "border-success bg-success-soft/55" : "border-line bg-paper",
                      )}
                    >
                      <div>
                        <div className="font-semibold">{offer.supplier}</div>
                        <div className="mt-1 text-[0.62rem] text-ink-3">{offer.tag} · {offer.source}</div>
                      </div>
                      <span className="font-mono">{formatDecimal(offer.unitPrice)} TL</span>
                      <span>{offer.minimumOrder} {unit}</span>
                      <span>{offer.payment}</span>
                      <span className="text-right font-serif text-lg">
                        {formatCurrency(totals.get(offer.id)?.monthlyTotal ?? 0)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
              <div className="mt-4 rounded-xl border border-success/25 bg-success-soft/55 p-4 text-[0.78rem] leading-5">
                {recommended ? (
                  <>
                    <strong>{recommended.tag} karşılaştırılabilir ve en avantajlı.</strong>{" "}
                    Aylık maliyet {formatCurrency(totals.get(recommended.id)!.monthlyTotal)}.
                  </>
                ) : "Aylık ihtiyacınıza uygun, maliyeti daha düşük bir teklif bekleniyor."}
              </div>
            </div>
          ) : null}

          {step === 4 ? (
            <div className="grid gap-4 lg:grid-cols-[1.2fr_.8fr]">
              <div className="rounded-[1.3rem] bg-ink p-7 text-paper">
                <SectionLabel className="text-[var(--lime)]">05 · POTANSİYEL TASARRUF</SectionLabel>
                <div className="mt-7 grid gap-6 sm:grid-cols-2">
                  <div>
                    <div className="font-serif text-[3.3rem] leading-none">{monthlySaving === undefined ? "—" : formatCurrency(monthlySaving)}</div>
                    <div className="mt-2 text-[0.76rem] text-white/55">aylık potansiyel</div>
                  </div>
                  <div>
                    <div className="font-serif text-[3.3rem] leading-none">{annualSaving === undefined ? "—" : formatCurrency(annualSaving)}</div>
                    <div className="mt-2 text-[0.76rem] text-white/55">yıllık potansiyel</div>
                  </div>
                </div>
                {current && recommended && monthlySaving !== undefined && annualSaving !== undefined ? (
                  <div className="mt-8 rounded-xl border border-white/12 bg-white/6 p-4 font-mono text-[0.68rem] leading-6 text-white/72">
                    {formatCurrency(totals.get(current.id)!.monthlyTotal)} − {formatCurrency(totals.get(recommended.id)!.monthlyTotal)} = {formatCurrency(monthlySaving)} / ay
                    <br />
                    {formatCurrency(monthlySaving)} × 12 ay = {formatCurrency(annualSaving)} / yıl
                  </div>
                ) : null}
                <p className="mt-5 text-[0.75rem] leading-5 text-white/60">
                  Potansiyel tasarruf sizin teklifinize dayanır. Gerçekleşen tasarruf ancak yeni tedarikçi faturası geldikten sonra doğrulanır.
                </p>
              </div>
              <aside className="flex flex-col rounded-[1.3rem] border border-line bg-surface p-6">
                <span className="grid size-11 place-items-center rounded-full bg-success-soft text-success">
                  <ShieldCheck className="size-5" />
                </span>
                <h2 className="mt-6 font-serif text-[1.65rem] leading-tight">Hesap denetlendi</h2>
                <ul className="mt-5 space-y-3 text-[0.76rem] leading-5 text-ink-2">
                  <li>✓ Yalnızca sizin teklifleriniz kullanıldı</li>
                  <li>✓ Aynı ürün ve miktar karşılaştırıldı</li>
                  <li>✓ Nakliye ve asgari sipariş hesaba katıldı</li>
                  <li>✓ Sonuç “potansiyel” olarak etiketlendi</li>
                </ul>
                <Button
                  className="mt-auto h-10 rounded-full"
                  onClick={() => showToast("Karar notu taslak olarak kaydedildi")}
                >
                  Karar notunu kaydet
                </Button>
              </aside>
            </div>
          ) : null}
        </motion.div>
      </AnimatePresence>

      <div className="flex items-center justify-between gap-3 border-t border-line pt-4">
        <Button
          variant="outline"
          className="h-10 rounded-full"
          disabled={step === 0 || isBusy || offerSaving}
          onClick={() => setStep((currentStep) => Math.max(0, currentStep - 1))}
        >
          <ArrowLeft className="size-3.5" /> Geri
        </Button>
        {step < steps.length - 1 ? (
          <Button className="h-10 rounded-full px-5" onClick={goNext} disabled={isBusy || offerSaving}>
            {step === 1 ? `${selectedSuppliers.size} adayla devam et` : "Devam et"}
            <ArrowRight className="size-3.5" />
          </Button>
        ) : (
          <Link
            href="/overview"
            className={cn(buttonVariants(), "h-10 rounded-full px-5")}
          >
            Özete dön <ArrowRight className="size-3.5" />
          </Link>
        )}
      </div>
    </section>
  );
}

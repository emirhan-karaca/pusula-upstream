"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Camera,
  Check,
  FileSpreadsheet,
  LoaderCircle,
  Mic,
  PenLine,
  ShieldCheck,
  Upload,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

import { InvoicePreview } from "@/components/capture/invoice-preview";
import { InvoiceReview, readyToSave } from "@/components/capture/invoice-review";
import { useDemo } from "@/components/providers/demo-provider";
import { PageIntro } from "@/components/shared/page-intro";
import { SectionLabel } from "@/components/shared/section-label";
import { SourceStamp } from "@/components/shared/source-stamp";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import { api, USE_MOCK_API } from "@/lib/api";
import { formatDecimal, formatPercent } from "@/lib/format";
import {
  captureEntryOptions,
  excelDemo,
  invoiceRecord,
  manualEntryUnits,
  voiceDemo,
} from "@/lib/mock";
import type { ActivityEvent, InvoiceLine, InvoiceRecord, Opportunity, SseEnvelope } from "@/lib/types";
import { cn } from "@/lib/utils";

type CapturePhase =
  | "pick"
  | "upload"
  | "processing"
  | "review"
  | "voice"
  | "excel"
  | "manual"
  | "done";

type DoneKind = "invoice" | "voice" | "excel" | "manual";

function phaseForType(type?: string): CapturePhase {
  if (type === "invoice") return "upload";
  if (type === "voice") return "voice";
  if (type === "excel") return "excel";
  if (type === "manual") return "manual";
  return "pick";
}

function eventToActivity(event: SseEnvelope): ActivityEvent | null {
  if (!event.data || typeof event.data !== "object") return null;
  const data = event.data as Record<string, unknown>;
  if (!data.actor || !data.message) return null;
  return {
    id: event.id,
    actor: String(data.actor),
    tool: data.tool ? String(data.tool) : undefined,
    model: data.model ? String(data.model) : undefined,
    message: String(data.message),
    time: "şimdi",
    status: event.data.status ?? (event.event === "progress" ? "working" : "info"),
  };
}

export function CaptureFlow({ initialType }: { initialType?: string }) {
  const [phase, setPhase] = useState<CapturePhase>(() => phaseForType(initialType));
  const [doneKind, setDoneKind] = useState<DoneKind>("invoice");
  const [progress, setProgress] = useState(0);
  const [events, setEvents] = useState<ActivityEvent[]>([]);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [invoice, setInvoice] = useState<InvoiceRecord | null>(null);
  const [invoiceSignal, setInvoiceSignal] = useState<{ opportunity: Opportunity; unitLabel: string } | null>(null);
  const [fileName, setFileName] = useState<string>();
  const [lines, setLines] = useState<InvoiceLine[]>([]);
  const [voicePhase, setVoicePhase] = useState<"idle" | "recording" | "transcribing" | "review">("idle");
  const [manual, setManual] = useState({ product: "", quantity: "", price: "", supplier: "" });
  const [manualError, setManualError] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const {
    runInvoiceAnalysis,
    runInvoiceSave,
    mode,
    isBusy,
    markDemoStep,
  } = useDemo();
  const demo = mode === "demo";
  const synthetic = mode === "synthetic";
  const fileUpload = mode === "live" || demo;
  const demoOnlyRoute = phase === "voice" || phase === "excel" || phase === "manual";

  const goBack = () => {
    setPhase("pick");
    setVoicePhase("idle");
    setProgress(0);
    setEvents([]);
    setErrorMessage(null);
  };

  const startAnalysis = async (file?: File) => {
    if (isBusy || (file ? !fileUpload : !demo && !synthetic)) return;
    setFileName(file?.name);
    setInvoice(null);
    setInvoiceSignal(null);
    setLines([]);
    setPhase("processing");
    setProgress(6);
    setErrorMessage(null);
    setEvents([]);
    const result: { invoice?: InvoiceRecord } = {};
    try {
      await runInvoiceAnalysis((event) => {
        if (demo && event.event === "stream.started") markDemoStep(0);
        if (typeof event.data.progress === "number") setProgress(event.data.progress);
        const activity = eventToActivity(event);
        if (activity) setEvents((current) => [...current, activity]);
        if (event.event === "review.required" && event.data.invoice) {
          result.invoice = event.data.invoice;
        }
      }, file);
      if (!result.invoice) throw new Error("İncelenecek fatura taslağı alınamadı.");
      setInvoice(result.invoice);
      setLines(result.invoice.lines);
      setProgress(100);
      if (demo) markDemoStep(1);
      setPhase("review");
    } catch (error) {
      setPhase("upload");
      setErrorMessage(error instanceof Error ? error.message : "Fatura analiz edilemedi.");
    }
  };

  const saveInvoice = async () => {
    if (!invoice || !readyToSave(invoice, lines, demo) || isBusy) return;
    setErrorMessage(null);
    try {
      await runInvoiceSave({ ...invoice, lines }, () => undefined);
      const overview = demo ? await api.overview.get().catch(() => null) : null;
      const opportunity = overview?.opportunities.find((item) =>
        lines.some((line) =>
          line.name?.toLocaleLowerCase("tr-TR").startsWith(item.productName.toLocaleLowerCase("tr-TR")),
        ),
      );
      const product = overview?.products.find((item) => item.id === opportunity?.productId);
      if (opportunity && product) setInvoiceSignal({ opportunity, unitLabel: product.unitLabel });
      if (demo) markDemoStep(2);
      setDoneKind("invoice");
      setPhase("done");
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Fatura kaydedilemedi.");
    }
  };

  const startVoice = () => {
    setVoicePhase("recording");
    window.setTimeout(() => {
      setVoicePhase("transcribing");
      window.setTimeout(() => setVoicePhase("review"), 1100);
    }, 2200);
  };

  const finishVoice = () => {
    setVoicePhase("transcribing");
    window.setTimeout(() => setVoicePhase("review"), 900);
  };

  const saveManual = () => {
    if (!manual.product || !manual.quantity || !manual.price) {
      setManualError(true);
      return;
    }
    setManualError(false);
    setDoneKind("manual");
    setPhase("done");
  };

  return (
    <section className="flex flex-col gap-6">
      {errorMessage ? <p role="alert" className="rounded-xl border border-danger/25 bg-danger-soft px-4 py-3 text-sm text-danger">{errorMessage}</p> : null}
      {!demo && demoOnlyRoute ? (
        <div className="rounded-xl border bg-surface p-5">
          <p>Bu giriş türü demo modunda kullanılabilir.</p>
          <Button className="mt-3" onClick={() => setPhase("upload")}>Fatura yükle</Button>
        </div>
      ) : null}
      {phase !== "pick" && phase !== "done" ? (
        <button
          type="button"
          onClick={goBack}
          disabled={isBusy}
          className="flex w-fit items-center gap-1.5 text-[0.78rem] text-ink-2 transition-colors hover:text-ink"
        >
          <ArrowLeft className="size-3.5" /> Kayıt türleri
        </button>
      ) : null}

      <AnimatePresence mode="wait" initial={false}>
        <motion.div
          key={phase + "-" + voicePhase}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -5 }}
          transition={{ duration: 0.25 }}
          className="flex flex-col gap-6"
        >
          {phase === "pick" ? (
            <>
              <PageIntro
                eyebrow="KAYIT EKLE"
                title="Elinizde ne varsa, onunla başlayın."
                description={demo ? "Fatura, ses kaydı, Excel ya da kısa bir form." : "Faturadan çıkarılan satın alma satırlarını kaydetmeden önce doğrulayın."}
              />
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {captureEntryOptions.filter((item) => demo || item.id === "invoice").map((item, index) => {
                  const Icon =
                    item.id === "invoice"
                      ? Camera
                      : item.id === "voice"
                        ? Mic
                        : item.id === "excel"
                          ? FileSpreadsheet
                          : PenLine;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setPhase(phaseForType(item.id))}
                      className={cn(
                        "group flex min-h-[170px] flex-col gap-3 rounded-[1.25rem] border p-5 text-left transition-transform hover:-translate-y-0.5",
                        index === 0
                          ? "border-ink bg-ink text-paper sm:col-span-2"
                          : "border-line bg-surface text-ink",
                      )}
                    >
                      <div className="flex w-full items-center justify-between">
                        <Icon className={cn("size-7", index === 0 && "text-[var(--lime)]")} strokeWidth={1.4} />
                        <span className={cn("font-mono text-[0.6rem] tracking-[0.08em] text-ink-3", index === 0 && "text-[var(--lime)]") }>
                          {item.meta}
                        </span>
                      </div>
                      <div className="mt-auto font-serif text-[1.55rem] leading-tight">
                        {synthetic ? "Sentetik fatura" : item.title}
                      </div>
                      <p className={cn("text-[0.78rem] leading-5 text-ink-2", index === 0 && "text-white/70") }>
                        {synthetic ? "Sunucudaki onaylı örneği analiz edin." : item.description}
                      </p>
                    </button>
                  );
                })}
              </div>
              <div className="grid overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-3 sm:gap-px">
                {[
                  ["1 · OKURUM", "Ürün, miktar, paket, fiyat, tarih ve tedarikçiyi çıkarırım."],
                  ["2 · SİZ KONTROL EDERSİNİZ", "Emin olmadığım alanları işaretlerim; düzeltip onaylarsınız."],
                  ["3 · ANALİZ EDERİM", "Fiyatınızı kendi geçmişiniz ve bağımsız referansla karşılaştırırım."],
                ].map(([title, text]) => (
                  <div key={title} className="bg-paper p-4">
                    <div className="font-mono text-[0.65rem] text-ink-3">{title}</div>
                    <p className="mt-1.5 text-[0.76rem] leading-5">{text}</p>
                  </div>
                ))}
              </div>
              <p className="flex items-center gap-2 text-[0.7rem] leading-5 text-ink-2">
                <ShieldCheck className="size-4 shrink-0 text-success" />
                Onaya gelen fatura taslağı ürün, miktar ve fiyat bilgilerini içerir.
              </p>
            </>
          ) : null}

          {phase === "upload" && synthetic ? (
            <>
              <PageIntro
                eyebrow="GÖRSEL FATURA ANALİZİ"
                title="Onaylı sentetik fatura"
                description="Glimmer örnek görselden ürünleri, fiyatları, KDV ve toplamları çıkarır."
              />
              <div className="flex flex-col items-start gap-4 rounded-[1.5rem] border border-line bg-surface p-6">
                <p className="text-sm text-ink-2">Sunucudaki hackathon faturasını analiz edin ve kayıttan önce taslağı kontrol edin.</p>
                <Button
                  type="button"
                  onClick={() => void startAnalysis()}
                  disabled={isBusy}
                  className="h-12 rounded-full bg-ink px-5 text-paper hover:bg-ink/90"
                >
                  <Camera className="size-4" /> Sentetik faturayı analiz et
                </Button>
              </div>
            </>
          ) : null}

          {phase === "upload" && fileUpload ? (
            <>
              <PageIntro
                eyebrow="FATURA ANALİZİ"
                title="Fatura fotoğrafı veya PDF"
                description="Fotoğraf veya metin katmanlı PDF yükleyin. Okunamayan alanlar kontrol ekranında işaretlenir."
              />
              <div className="flex flex-col items-center gap-5 rounded-[1.5rem] border-2 border-dashed border-line-strong bg-surface px-6 py-10 text-center sm:py-12">
                <div className="relative grid h-[72px] w-24 place-items-center rounded-[0.9rem] border-2 border-ink">
                  <span className="size-8 rounded-full border-2 border-ink" />
                  <span className="absolute -top-2 left-4 h-2.5 w-7 rounded-t border-2 border-b-0 border-ink" />
                </div>
                <div>
                  <p className="text-[0.94rem] font-medium">
                    Faturayı düz bir zemine koyun, dört köşesi görünsün.
                  </p>
                  <p className="mx-auto mt-2 max-w-md text-[0.78rem] leading-5 text-ink-2">
                    {demo ? "Örnek faturayla deneyin veya bir dosya seçin." : "Belge yerelde okunur ve temizlenen metin analiz edilir."}
                  </p>
                </div>
                <div className="flex w-full max-w-lg flex-wrap justify-center gap-2.5">
                  {demo ? <Button
                    type="button"
                    onClick={() => void startAnalysis()}
                    className="h-12 flex-1 rounded-full bg-ink px-5 text-paper hover:bg-ink/90"
                  >
                    <Camera className="size-4" /> Örnek faturayı analiz et
                  </Button> : null}
                  <Button
                    type="button"
                    variant="outline"
                    onClick={() => inputRef.current?.click()}
                    className="h-12 flex-1 rounded-full border-line-strong bg-transparent px-5"
                  >
                    <Upload className="size-4" /> PDF veya fotoğraf seç
                  </Button>
                  <input
                    ref={inputRef}
                    type="file"
                    aria-label="Fatura dosyası"
                    accept="application/pdf,image/jpeg,image/png,image/webp"
                    className="sr-only"
                    onChange={(event) => {
                      const file = event.currentTarget.files?.[0];
                      if (file) void startAnalysis(file);
                    }}
                  />
                </div>
                <span className="font-mono text-[0.62rem] tracking-[0.06em] text-ink-3">
                  {USE_MOCK_API ? "TARAYICI İÇİ DEMO" : "FATURA ANALİZİ · YEREL API"}
                </span>
              </div>
            </>
          ) : null}

          {phase === "processing" ? (
            <>
              <div className="flex flex-wrap items-center gap-3">
                <div className="min-w-[230px] flex-1">
                  <h1 className="font-serif text-[2rem] leading-tight sm:text-[2.4rem]">
                    Faturanızı okuyorum…
                  </h1>
                  <p className="mt-1 text-[0.75rem] text-ink-2">
                    Alanlar çıktıkça Uzman Masası güncellenir.
                  </p>
                </div>
                <span className="flex items-center gap-2 rounded-full bg-ink px-3 py-2 font-mono text-[0.64rem] text-paper">
                  <LoaderCircle className="size-3.5 animate-spin text-[var(--lime)]" />
                  ANALİZ · %{progress}
                </span>
              </div>
              <Progress value={progress} className="h-1.5 bg-paper-deep [&_[data-slot=progress-indicator]]:bg-success" />
              <div className="grid items-start gap-4 xl:grid-cols-2">
                {fileName ? (
                  <div className="rounded-[1.2rem] border border-line bg-surface p-5">
                    <SectionLabel>Yüklenen belge</SectionLabel>
                    <p className="mt-3 break-all text-sm">{fileName}</p>
                  </div>
                ) : demo ? <InvoicePreview invoice={invoiceRecord} scanning /> : null}
                <div className="rounded-[1.2rem] border border-line bg-surface p-4">
                  <SectionLabel>Canlı olay akışı · SSE</SectionLabel>
                  <div className="mt-2 space-y-1">
                    {events.length === 0 ? (
                      <div className="flex items-center gap-2 py-4 text-[0.78rem] text-ink-2">
                        <LoaderCircle className="size-4 animate-spin" /> Akış bağlanıyor…
                      </div>
                    ) : (
                      events.map((event) => (
                        <div key={event.id} className="flex gap-2.5 border-b border-line/60 py-2.5">
                          {event.status === "success" ? (
                            <Check className="mt-0.5 size-4 shrink-0 text-success" />
                          ) : <LoaderCircle className="mt-0.5 size-4 shrink-0 text-ink-3" />}
                          <div>
                            <p className="text-[0.78rem] leading-5">{event.message}</p>
                            <p className="mt-1 font-mono text-[0.6rem] text-ink-3">
                              {event.actor}{event.tool ? " · " + event.tool : ""}
                            </p>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </>
          ) : null}

          {phase === "review" && invoice ? (
            <InvoiceReview
              invoice={invoice}
              lines={lines}
              demo={mode === "demo"}
              busy={isBusy}
              onInvoiceChange={setInvoice}
              onLineChange={(id, values) => setLines((current) => current.map((line) =>
                line.id === id ? { ...line, ...values } : line,
              ))}
              onSave={() => void saveInvoice()}
            />
          ) : null}

          {demo && phase === "voice" ? (
            <>
              <PageIntro
                eyebrow="SESLİ KAYIT"
                title="Sesle anlatın, gerisini ben yazarım."
                description="Gerçek kişisel ses kullanılmaz. Bu adım sentetik Türkçe kayıt akışını canlandırır."
              />
              <div className="flex flex-col gap-5 rounded-[1.5rem] bg-ink p-6 text-paper sm:p-8">
                <SectionLabel className="text-white/50">
                  MUSE VOICE TRANSCRIBE → MUSE GLIMMER
                </SectionLabel>
                {voicePhase === "idle" ? (
                  <div className="flex flex-col items-center gap-4 py-4 text-center">
                    <button
                      type="button"
                      onClick={startVoice}
                      aria-label="Kayda başla"
                      className="grid size-24 place-items-center rounded-full bg-[var(--lime)] text-ink shadow-[0_0_0_10px_rgba(190,225,110,.12)] transition-transform hover:scale-105"
                    >
                      <Mic className="size-9" strokeWidth={2} />
                    </button>
                    <p className="font-medium">Dokunun ve anlatın</p>
                    <p className="max-w-xl font-serif text-[1.25rem] leading-7 text-white/70 italic">
                      “{voiceDemo.transcript}”
                    </p>
                  </div>
                ) : null}
                {voicePhase === "recording" ? (
                  <div className="flex flex-col items-center gap-5 py-3">
                    <div className="flex h-14 items-center gap-1">
                      {Array.from({ length: 26 }).map((_, index) => (
                        <motion.span
                          key={index}
                          className="block h-12 w-1 rounded-full bg-[var(--lime)]"
                          animate={{ scaleY: [0.2, 1, 0.25] }}
                          transition={{
                            duration: 0.7 + (index % 5) * 0.11,
                            repeat: Infinity,
                            delay: index * 0.035,
                          }}
                        />
                      ))}
                    </div>
                    <Button
                      type="button"
                      onClick={finishVoice}
                      className="h-12 rounded-full bg-paper px-6 text-ink hover:bg-paper/90"
                    >
                      Bitir
                    </Button>
                  </div>
                ) : null}
                {voicePhase === "transcribing" ? (
                  <div className="flex min-h-[170px] flex-col justify-center gap-4">
                    <p className="font-serif text-[1.5rem] leading-8">{voiceDemo.transcript}</p>
                    <div className="flex items-center gap-2 text-[0.78rem] text-[var(--lime)]">
                      <LoaderCircle className="size-4 animate-spin" />
                      Muse Glimmer bilgileri yapılandırıyor
                    </div>
                  </div>
                ) : null}
                {voicePhase === "review" ? (
                  <div className="flex flex-col gap-4">
                    <p className="font-serif text-[1.2rem] leading-7 text-white/65 italic">
                      “{voiceDemo.transcript}”
                    </p>
                    <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                      {voiceDemo.fields.map(([label, value]) => (
                        <div key={label} className="rounded-xl bg-white/[0.06] p-3">
                          <div className="text-[0.68rem] text-white/50">{label}</div>
                          <div className="mt-1 text-[0.82rem] font-medium">{value}</div>
                        </div>
                      ))}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        onClick={() => {
                          setDoneKind("voice");
                          setPhase("done");
                        }}
                        className="h-11 rounded-full bg-[var(--lime)] px-5 text-ink hover:bg-[var(--lime)]/90"
                      >
                        Onayla ve kaydet
                      </Button>
                      <Button
                        type="button"
                        variant="outline"
                        onClick={startVoice}
                        className="h-11 rounded-full border-white/20 bg-transparent px-5 text-paper hover:bg-white/10 hover:text-paper"
                      >
                        Yeniden kaydet
                      </Button>
                    </div>
                  </div>
                ) : null}
                <p className="border-t border-white/10 pt-3 font-mono text-[0.58rem] tracking-[0.05em] text-white/35">
                  PROTOTİP · SES KAYDI SİMÜLE EDİLİR · ONAYINIZ OLMADAN KAYDEDİLMEZ
                </p>
              </div>
            </>
          ) : null}

          {demo && phase === "excel" ? (
            <>
              <PageIntro
                eyebrow="EXCEL AKTARIMI"
                title={excelDemo.fileName}
                description={excelDemo.rowCount + " satır · 6 sütun · sentetik demo dosyası"}
              />
              <div className="rounded-[1.2rem] border border-line bg-surface p-5">
                <SectionLabel>Sütun eşleştirme · Muse Glimmer</SectionLabel>
                <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                  {excelDemo.mappings.map(([source, target]) => (
                    <div
                      key={source}
                      className="flex items-center justify-between gap-3 rounded-xl border border-line/70 px-3 py-2.5 text-[0.78rem]"
                    >
                      <span className="font-mono text-ink-2">“{source}”</span>
                      <span>→ {target} ✓</span>
                    </div>
                  ))}
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-[1.1rem] bg-success-soft p-5">
                  <div className="font-serif text-[2.6rem] leading-none text-success">{excelDemo.readyCount}</div>
                  <p className="mt-2 text-[0.8rem]">satır aktarıma hazır</p>
                </div>
                <div className="rounded-[1.1rem] bg-danger-soft p-5">
                  <div className="font-serif text-[2.6rem] leading-none text-danger">{excelDemo.skippedCount}</div>
                  <p className="mt-2 text-[0.8rem]">satır sorunlu</p>
                  {excelDemo.issues.map((issue) => (
                    <p key={issue} className="mt-2 text-[0.72rem] leading-5 text-ink-2">{issue}</p>
                  ))}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-3">
                <Button
                  type="button"
                  onClick={() => {
                    setDoneKind("excel");
                    setPhase("done");
                  }}
                  className="h-12 rounded-full bg-ink px-6 text-paper hover:bg-ink/90"
                >
                  22 satırı aktar
                </Button>
                <span className="text-[0.7rem] text-ink-2">Sorunlu 2 satır aktarılmaz.</span>
              </div>
            </>
          ) : null}

          {demo && phase === "manual" ? (
            <>
              <PageIntro
                eyebrow="MANUEL GİRİŞ"
                title="Tek bir alımı kaydedin"
                description="Fiyat olmadan maliyet analizi yapamam; tedarikçi alanı ise isteğe bağlıdır."
              />
              <div className="grid max-w-3xl gap-3.5 rounded-[1.2rem] border border-line bg-surface p-5 sm:grid-cols-2">
                <label className="flex flex-col gap-1.5 text-[0.7rem] text-ink-2 sm:col-span-2">
                  Ürün
                  <Input
                    value={manual.product}
                    onChange={(event) => setManual((current) => ({ ...current, product: event.target.value }))}
                    placeholder="Örn. Yumurta, 30’lu viyol"
                    className="h-11 rounded-xl bg-white text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1.5 text-[0.7rem] text-ink-2">
                  Miktar
                  <Input
                    value={manual.quantity}
                    onChange={(event) => setManual((current) => ({ ...current, quantity: event.target.value }))}
                    placeholder="40"
                    className="h-11 rounded-xl bg-white text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1.5 text-[0.7rem] text-ink-2">
                  Birim
                  <select className="h-11 rounded-xl border border-input bg-white px-3 text-sm text-ink">
                    {manualEntryUnits.map((unit) => <option key={unit}>{unit}</option>)}
                  </select>
                </label>
                <label className="flex flex-col gap-1.5 text-[0.7rem] text-ink-2">
                  Birim fiyat (TL, KDV hariç)
                  <Input
                    value={manual.price}
                    onChange={(event) => setManual((current) => ({ ...current, price: event.target.value }))}
                    placeholder="165,00"
                    className="h-11 rounded-xl bg-white text-ink"
                  />
                </label>
                <label className="flex flex-col gap-1.5 text-[0.7rem] text-ink-2">
                  Tedarikçi
                  <Input
                    value={manual.supplier}
                    onChange={(event) => setManual((current) => ({ ...current, supplier: event.target.value }))}
                    placeholder="Opsiyonel"
                    className="h-11 rounded-xl bg-white text-ink"
                  />
                </label>
                {manualError ? (
                  <div className="rounded-xl bg-danger-soft p-3 text-[0.78rem] text-danger sm:col-span-2">
                    Ürün, miktar ve birim fiyat gerekli. Fiyat olmadan maliyet analizi yapamam.
                  </div>
                ) : null}
                <Button
                  type="button"
                  onClick={saveManual}
                  className="h-12 w-fit rounded-full bg-ink px-6 text-paper hover:bg-ink/90 sm:col-span-2"
                >
                  Kaydet
                </Button>
              </div>
            </>
          ) : null}

          {phase === "done" ? (
            <>
              <div className="grid size-12 place-items-center rounded-full bg-success-soft text-success">
                <Check className="size-6" />
              </div>
              <PageIntro
                eyebrow="KAYIT TAMAMLANDI"
                title={
                  doneKind === "invoice"
                    ? lines.length + " kalem kaydedildi."
                    : doneKind === "voice"
                      ? "Süt tüketiminiz 500 L/ay olarak kaydedildi."
                      : doneKind === "excel"
                        ? "22 satır aktarıldı, 2 satır atlandı."
                        : "Kaydedildi: " + manual.product
                }
              />
              {doneKind === "invoice" ? (
                <div className="flex max-w-3xl flex-col gap-3 rounded-[1.35rem] bg-ink p-6 text-paper">
                  <SectionLabel className="text-[var(--lime)]">
                    {demo ? "UZMAN · DEMO ANALİZİ" : "SATIN ALMA KAYDI"}
                  </SectionLabel>
                  {invoiceSignal ? (
                    <p className="font-serif text-[1.55rem] leading-8">
                      {invoiceSignal.opportunity.productName} için {formatDecimal(invoiceSignal.opportunity.currentPrice)} {invoiceSignal.unitLabel} ödediniz.
                      {" "}Beklenen referans {formatDecimal(invoiceSignal.opportunity.expectedPrice)} {invoiceSignal.unitLabel}
                      {" "}· <span className="text-[#f0c77a]">{formatPercent(invoiceSignal.opportunity.deviationPercent)} sapma.</span>
                    </p>
                  ) : (
                    <p className="font-serif text-[1.55rem] leading-8">Satın alma geçmişiniz güncellendi.</p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <Link
                      href={invoiceSignal ? "/opportunities/" + invoiceSignal.opportunity.id : "/purchases"}
                      className={cn(
                        buttonVariants(),
                        "h-11 rounded-full bg-[var(--lime)] px-5 text-ink hover:bg-[var(--lime)]/90",
                      )}
                    >
                      {invoiceSignal ? "Fırsatı incele" : "Satın alma geçmişine git"}
                    </Link>
                    <Button
                      type="button"
                      variant="outline"
                      onClick={goBack}
                      className="h-11 rounded-full border-white/20 bg-transparent px-5 text-paper hover:bg-white/10 hover:text-paper"
                    >
                      Başka kayıt ekle
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="max-w-2xl rounded-[1.2rem] border border-line bg-surface p-5">
                  <p className="text-[0.82rem] leading-6 text-ink-2">
                    {doneKind === "voice"
                      ? "Toplam maliyet hesaplarında bu miktarı esas alacağım. Faturalarınızla çelişirse size sorarım."
                      : doneKind === "excel"
                        ? "Aktarılan satırlar 6 ürünle eşleşti. Yeni bir fırsat sinyali oluşmadı."
                        : "Ürün geçmişinizle eşleştirdim. Bir sonraki fiyat noktasında karşılaştırma yapacağım."}
                  </p>
                  <Button type="button" variant="outline" onClick={goBack} className="mt-4 rounded-full">
                    Başka kayıt ekle
                  </Button>
                </div>
              )}
              <SourceStamp>KAYNAK · Sizin girişiniz · Firewall ✓</SourceStamp>
            </>
          ) : null}
        </motion.div>
      </AnimatePresence>
    </section>
  );
}

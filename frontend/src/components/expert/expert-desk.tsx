"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowUp, Bot, Check, LockKeyhole, ShieldAlert, Sparkles } from "lucide-react";

import { useDemo } from "@/components/providers/demo-provider";
import { ActivityRow } from "@/components/shared/activity-row";
import { PageIntro } from "@/components/shared/page-intro";
import { SectionLabel } from "@/components/shared/section-label";
import { SourceStamp } from "@/components/shared/source-stamp";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { expertSuggestions, initialChat } from "@/lib/mock";
import type { ChatMessage, SseEnvelope } from "@/lib/types";
import { cn } from "@/lib/utils";

function readEventMessage(event: SseEnvelope) {
  const data = event.data as Record<string, unknown>;
  return typeof data.message === "string" ? data.message : null;
}

export function ExpertDesk() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [question, setQuestion] = useState("");
  const [trace, setTrace] = useState<string[]>([]);
  const { mode, activity, runExpert, isBusy, markDemoStep, showToast } = useDemo();
  const demo = mode === "demo";
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [messages, trace]);

  if (mode === "synthetic") {
    return (
      <section className="flex flex-col gap-6">
        <PageIntro
          eyebrow="UZMAN MASASI · SENTETİK"
          title="Fatura işlem günlüğü"
          description="Bu oturumda backend’den gelen görsel analiz ve kayıt olayları."
        />
        <div className="rounded-[1.35rem] border border-line bg-surface p-4 sm:p-6">
          {activity.length
            ? activity.map((event) => <ActivityRow key={event.id} event={event} />)
            : <p className="text-sm text-ink-2">Bu oturumda henüz işlem yok.</p>}
        </div>
      </section>
    );
  }

  const ask = async (value: string) => {
    const clean = value.trim();
    if (!clean || isBusy) return;

    setQuestion("");
    setTrace([]);
    setMessages((current) => [
      ...current,
      { id: `user-${Date.now()}`, role: "user", text: clean },
    ]);

    try {
      const answer = await runExpert(clean, (event) => {
        const message = readEventMessage(event);
        if (message) setTrace((current) => [...current, message].slice(-3));
      });
      if (!answer) throw new Error("Uzman yanıtı alınamadı.");
      setMessages((current) => [
        ...current,
        {
          id: `assistant-${Date.now()}`,
          role: answer.blocked ? "firewall" : "assistant",
          text: answer.text,
          sourceStamp: answer.sourceStamp,
          blocked: answer.blocked,
          alternative: answer.alternative,
        },
      ]);
      if (answer.blocked) markDemoStep(8);
    } catch (error) {
      setQuestion(clean);
      showToast(error instanceof Error ? error.message : "Uzman yanıtı alınamadı.");
    } finally {
      setTrace([]);
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void ask(question);
  };

  return (
    <section className="flex flex-col gap-6">
      <PageIntro
        eyebrow={
          <span className="flex items-center gap-2">
            <span className="size-2 animate-pulse rounded-full bg-success" />
            {demo ? "UZMAN MASASI · DEMO" : "UZMAN MASASI"}
          </span>
        }
        title={
          <>
            Satın alma verinizle konuşun. <em className="text-success">Sınırlar içinde.</em>
          </>
        }
        description="Maliyet artışlarını açıklar, kendi tekliflerinizi karşılaştırır ve fırsatları özetler. Her soru yanıtlanmadan önce kaynak ve gizlilik denetiminden geçer."
      />

      <div className="grid min-h-[650px] overflow-hidden rounded-[1.35rem] border border-line bg-surface xl:grid-cols-[1fr_280px]">
        <div className="flex min-w-0 flex-col">
          <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3 sm:px-5">
            <div className="flex items-center gap-2.5">
              <span className="grid size-8 place-items-center rounded-full bg-ink text-[var(--lime)]">
                <Bot className="size-4" />
              </span>
              <div>
                <div className="text-[0.78rem] font-semibold">Satın alma uzmanı</div>
                <div className="font-mono text-[0.56rem] text-ink-3">{demo ? "Sentetik demo akışı" : "Backend olay akışı"}</div>
              </div>
            </div>
            <span className="flex items-center gap-1.5 rounded-full bg-success-soft px-2.5 py-1.5 text-[0.62rem] text-success">
              <Check className="size-3" /> Firewall aktif
            </span>
          </div>

          <div className="flex-1 space-y-5 overflow-y-auto p-4 sm:p-6">
            <AnimatePresence initial={false}>
              {(demo ? [...initialChat, ...messages] : messages).map((message) => (
                <motion.div
                  key={message.id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  className={cn(
                    "flex",
                    message.role === "user" ? "justify-end" : "justify-start",
                  )}
                >
                  <div
                    className={cn(
                      "max-w-[88%] rounded-[1.1rem] px-4 py-3 text-[0.82rem] leading-6 sm:max-w-[76%]",
                      message.role === "user" && "rounded-br-sm bg-ink text-paper",
                      message.role === "assistant" && "rounded-bl-sm border border-line bg-paper",
                      message.role === "firewall" && "rounded-bl-sm border border-danger/25 bg-danger-soft/55",
                    )}
                  >
                    {message.blocked ? (
                      <div className="mb-2 flex items-center gap-2 font-mono text-[0.6rem] tracking-[.06em] text-danger">
                        <ShieldAlert className="size-3.5" /> FIREWALL · ENGELLENDİ
                      </div>
                    ) : null}
                    <p>{message.text}</p>
                    {message.alternative ? (
                      <div className="mt-3 rounded-lg border border-danger/15 bg-surface/80 p-3 text-[0.74rem] leading-5 text-ink-2">
                        <strong className="text-ink">Güvenli alternatif:</strong> {message.alternative}
                      </div>
                    ) : null}
                    {message.sourceStamp ? (
                      <div className="mt-3 font-mono text-[0.57rem] leading-4 text-ink-3">
                        {message.sourceStamp}
                      </div>
                    ) : null}
                  </div>
                </motion.div>
              ))}
            </AnimatePresence>

            {isBusy ? (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                className="w-fit max-w-[82%] rounded-[1.1rem] rounded-bl-sm border border-line bg-paper p-4"
              >
                <div className="flex items-center gap-2 text-[0.72rem]">
                  <Sparkles className="size-3.5 animate-pulse text-success" /> Uzman çalışıyor
                </div>
                <div className="mt-3 space-y-1.5">
                  {trace.length ? trace.map((item) => (
                    <div key={item} className="font-mono text-[0.58rem] text-ink-3">· {item}</div>
                  )) : <div className="h-2 w-40 animate-pulse rounded bg-line" />}
                </div>
              </motion.div>
            ) : null}
            <div ref={endRef} />
          </div>

          <div className="border-t border-line bg-paper/60 p-3 sm:p-4">
            <div className="mb-3 flex gap-2 overflow-x-auto pb-1">
              {(demo ? expertSuggestions : []).map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  onClick={() => void ask(suggestion)}
                  disabled={isBusy}
                  className="shrink-0 rounded-full border border-line bg-surface px-3 py-2 text-[0.66rem] text-ink-2 transition-colors hover:border-ink hover:text-ink disabled:opacity-50"
                >
                  {suggestion}
                </button>
              ))}
            </div>
            <form onSubmit={onSubmit} className="flex items-end gap-2 rounded-xl border border-line bg-surface p-2 focus-within:border-ink">
              <Textarea
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void ask(question);
                  }
                }}
                placeholder={demo ? "Süt maliyetim neden arttı?" : "Satın alma kayıtlarınızla ilgili soru sorun"}
                className="min-h-11 resize-none border-0 bg-transparent px-2 py-2.5 shadow-none focus-visible:ring-0"
                rows={1}
              />
              <Button
                type="submit"
                size="icon"
                disabled={!question.trim() || isBusy}
                className="size-10 shrink-0 rounded-full bg-ink"
                aria-label="Soruyu gönder"
              >
                <ArrowUp className="size-4" />
              </Button>
            </form>
          </div>
        </div>

        <aside className="hidden border-l border-line bg-paper/75 p-5 xl:block">
          <SectionLabel>UZMANIN SINIRLARI</SectionLabel>
          <div className="mt-5 space-y-4">
            {[
              ["Yapabilir", "Kendi faturalarınızı açıklamak, bağımsız referansla karşılaştırmak, kendi tekliflerinizi hesaplamak."],
              ["Yapamaz", "Rakip fiyatı göstermek, özel veriden ortalama üretmek, sizin adınıza tedarikçiyle iletişim kurmak."],
            ].map(([title, text], index) => (
              <div key={title} className="border-b border-line pb-4">
                <div className={cn("text-[0.72rem] font-semibold", index ? "text-danger" : "text-success")}>{title}</div>
                <p className="mt-2 text-[0.68rem] leading-5 text-ink-2">{text}</p>
              </div>
            ))}
          </div>
          <div className="mt-6 rounded-xl bg-ink p-4 text-paper">
            <LockKeyhole className="size-4 text-[var(--lime)]" />
            <div className="mt-4 font-serif text-[1.2rem]">Özel veri, özel kalır.</div>
            <p className="mt-2 text-[0.66rem] leading-5 text-white/60">
              Aynı gizlilik kuralı her işletme için ayrı uygulanır. İsimleri kaldırmak bu sınırı değiştirmez.
            </p>
          </div>
          <SourceStamp className="mt-4">{demo ? "SSE · sentetik demo" : "SSE · backend olayları"}</SourceStamp>
        </aside>
      </div>
    </section>
  );
}

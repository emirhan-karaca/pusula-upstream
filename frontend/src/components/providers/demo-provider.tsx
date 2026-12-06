"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { api, USE_MOCK_API } from "@/lib/api";
import { initialActivity } from "@/lib/mock";
import type { ActivityEvent, ExpertAnswer, InvoiceRecord, SseEnvelope } from "@/lib/types";
import type { BackendMode } from "@/types/domain";

type EventCallback = (event: SseEnvelope) => void;

interface DemoContextValue {
  mode: BackendMode | "connecting" | "unavailable";
  activity: ActivityEvent[];
  isBusy: boolean;
  busyLabel: string;
  toast: string | null;
  completedSteps: Set<number>;
  runInvoiceAnalysis: (onEvent: EventCallback, file?: File) => Promise<void>;
  runInvoiceSave: (invoice: InvoiceRecord, onEvent: EventCallback) => Promise<void>;
  runVoiceOffer: (id: string, onEvent: EventCallback, file?: File) => Promise<void>;
  runExpert: (question: string, onEvent: EventCallback) => Promise<ExpertAnswer | null>;
  markDemoStep: (step: number) => void;
  showToast: (message: string) => void;
}

const DemoContext = createContext<DemoContextValue | null>(null);

function createActivity(event: SseEnvelope): ActivityEvent | null {
  const { actor, answer, message, model, tool, allowed, status } = event.data;
  if (!message && !answer) return null;

  return {
    id: event.id + "-" + Date.now(),
    actor: actor ?? "Uzman",
    tool,
    model,
    message: message ?? answer?.text ?? "İşlem güncellendi",
    time: "şimdi",
    status: event.event === "stream.error"
      ? "error"
      : event.event === "firewall.verdict" && (allowed === false || answer?.blocked)
        ? "blocked"
        : status ?? (event.event === "progress" || event.event === "stream.started" || event.event === "review.required"
          ? "working" : "success"),
  };
}

export function DemoProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState<DemoContextValue["mode"]>(USE_MOCK_API ? "demo" : "connecting");
  const [activity, setActivity] = useState<ActivityEvent[]>(USE_MOCK_API ? initialActivity : []);
  const [busyLabel, setBusyLabel] = useState("Hazır · yeni kayıt bekliyorum");
  const [isBusy, setIsBusy] = useState(false);
  const streamActive = useRef(false);
  const [toast, setToast] = useState<string | null>(null);
  const [completedSteps, setCompletedSteps] = useState<Set<number>>(
    () => new Set<number>(),
  );

  useEffect(() => {
    if (USE_MOCK_API) return;
    const controller = new AbortController();
    api.status.get({ signal: controller.signal }).then(
      (response) => {
        if (!controller.signal.aborted) setMode(response.mode);
      },
      () => {
        if (!controller.signal.aborted) setMode("unavailable");
      },
    );
    return () => controller.abort();
  }, []);

  const pushActivity = useCallback((event: SseEnvelope) => {
    const item = createActivity(event);
    if (!item) return;
    setActivity((current) => [item, ...current].slice(0, 18));
  }, []);

  const consume = useCallback(
    async (
      stream: AsyncGenerator<SseEnvelope>,
      label: string,
      onEvent: EventCallback,
    ) => {
      if (streamActive.current) throw new Error("Devam eden işlemin bitmesini bekleyin.");
      streamActive.current = true;
      setIsBusy(true);
      setBusyLabel(label);
      let streamReportedError = false;
      try {
        for await (const event of stream) {
          if (event.event === "stream.error") streamReportedError = true;
          pushActivity(event);
          onEvent(event);
          const data = event.data;
          if (data.message && event.event !== "stream.completed") {
            setBusyLabel(data.message);
          }
        }
      } catch (error) {
        if (!streamReportedError) {
          const failed: ActivityEvent = {
            id: crypto.randomUUID(),
            actor: "API",
            message: error instanceof Error ? error.message : "Bağlantı tamamlanamadı.",
            time: "şimdi",
            status: "error",
          };
          setActivity((current) => [failed, ...current].slice(0, 18));
        }
        throw error;
      } finally {
        streamActive.current = false;
        setIsBusy(false);
        setBusyLabel("Hazır · yeni kayıt bekliyorum");
      }
    },
    [pushActivity],
  );

  const runInvoiceAnalysis = useCallback(
    async (onEvent: EventCallback, file?: File) => {
      if (mode === "synthetic" && file) throw new Error("Bu çalışma alanı onaylı sentetik örneği kullanır.");
      const stream = mode === "synthetic" ? api.invoice.analyzeSynthetic() : api.invoice.analyze(file);
      await consume(stream, "Fatura API’sine bağlanılıyor", onEvent);
    },
    [consume, mode],
  );

  const runInvoiceSave = useCallback(
    async (invoice: InvoiceRecord, onEvent: EventCallback) => {
      await consume(api.invoice.save(invoice), "Kayıt ve kaynak denetleniyor", onEvent);
    },
    [consume],
  );

  const runVoiceOffer = useCallback(
    async (id: string, onEvent: EventCallback, file?: File) => {
      await consume(api.opportunities.transcribeOffer(id, file), "Sesli teklif işleniyor", onEvent);
    },
    [consume],
  );

  const runExpert = useCallback(
    async (question: string, onEvent: EventCallback) => {
      const result: { answer?: ExpertAnswer } = {};
      await consume(api.expert.stream(question), "Uzman düşünüyor", (event) => {
        if (event.data.answer) result.answer = event.data.answer;
        onEvent(event);
      });
      return result.answer ?? null;
    },
    [consume],
  );

  const markDemoStep = useCallback((step: number) => {
    setCompletedSteps((current) => {
      const next = new Set(current);
      next.add(step);
      return next;
    });
  }, []);

  const showToast = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(null), 2800);
  }, []);

  const value = useMemo<DemoContextValue>(
    () => ({
      mode,
      activity,
      isBusy,
      busyLabel,
      toast,
      completedSteps,
      runInvoiceAnalysis,
      runInvoiceSave,
      runVoiceOffer,
      runExpert,
      markDemoStep,
      showToast,
    }),
    [
      activity,
      busyLabel,
      completedSteps,
      isBusy,
      markDemoStep,
      mode,
      runExpert,
      runInvoiceAnalysis,
      runInvoiceSave,
      runVoiceOffer,
      showToast,
      toast,
    ],
  );

  return <DemoContext.Provider value={value}>{children}</DemoContext.Provider>;
}

export function useDemo() {
  const context = useContext(DemoContext);
  if (!context) throw new Error("useDemo must be used inside DemoProvider");
  return context;
}

import { compareOffers, marketDeviation } from "@/lib/domain/pricing";
import {
  auditRecords,
  createExpertStream,
  initialActivity,
  invoiceAnalysisStream,
  invoiceSaveStream,
  monthlySpend,
  offers,
  opportunities,
  overviewData,
  products,
  sourceLayers,
  suppliers,
} from "@/lib/mock";
import type {
  BackendMode,
  InvoiceRecord,
  Offer,
  OfferDraft,
  Opportunity,
  OpportunityDetail,
  OverviewData,
  PrivacyData,
  Product,
  SaveOfferRequest,
} from "@/types/domain";
import { streamEventNames, type MockStreamStep, type SseEnvelope } from "@/types/events";

export const API_ENDPOINTS = {
  health: "/health",
  overview: "/api/v1/overview",
  products: "/api/v1/products",
  opportunities: "/api/v1/opportunities",
  invoiceAnalyze: "/api/v1/invoices/analyze/stream",
  invoiceAnalyzeSynthetic: "/api/v1/invoices/synthetic/analyze/stream",
  invoiceSave: "/api/v1/invoices",
  expertStream: "/api/v1/expert/stream",
  privacy: "/api/v1/privacy",
  offerTranscribe: (id: string) =>
    "/api/v1/opportunities/" + encodeURIComponent(id) + "/offers/transcribe/stream",
  offerSave: (id: string) => "/api/v1/opportunities/" + encodeURIComponent(id) + "/offers",
} as const;

const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
export const USE_MOCK_API = process.env.NEXT_PUBLIC_USE_MOCK_API !== "false";
export const WORKSPACE_COOKIE = "mihenk_workspace";

function baseUrl() {
  if (typeof window === "undefined") return API_BASE_URL;
  const url = new URL(API_BASE_URL);
  const loopback = ["localhost", "127.0.0.1"];
  if (loopback.includes(url.hostname) && loopback.includes(window.location.hostname)) {
    url.hostname = window.location.hostname;
  }
  return url.toString().replace(/\/$/, "");
}

class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function request(endpoint: string, init?: RequestInit) {
  const response = await fetch(baseUrl() + endpoint, { cache: "no-store", credentials: "include", ...init });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof payload?.detail === "string" ? payload.detail : null;
    throw new ApiError(detail ?? "API isteği tamamlanamadı (" + response.status + ").", response.status);
  }
  return response;
}

async function jsonRequest<T>(endpoint: string, init?: RequestInit): Promise<T> {
  return (await request(endpoint, init)).json() as Promise<T>;
}

async function readOne<T>(endpoint: string, id: string, init?: RequestInit): Promise<T | undefined> {
  try {
    return await jsonRequest<T>(endpoint + "/" + encodeURIComponent(id), init);
  } catch (error) {
    if (!(error instanceof ApiError && error.status === 404)) throw error;
  }
}

function jsonBody(payload: object): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}

function uploadBody(file?: File): RequestInit {
  const body = new FormData();
  if (file) body.append("file", file);
  return { method: "POST", body };
}

function encodeSse(envelope: SseEnvelope) {
  const retry = envelope.retry === undefined ? "" : "retry: " + envelope.retry + "\n";
  return (
    "id: " + envelope.id + "\n" +
    "event: " + envelope.event + "\n" +
    retry +
    "data: " + JSON.stringify({ ...envelope.data, timestamp: envelope.timestamp }) + "\n\n"
  );
}

function createMockSseResponse(steps: MockStreamStep[]) {
  const encoder = new TextEncoder();
  let index = 0;
  let cancelled = false;
  const stream = new ReadableStream<Uint8Array>({
    async pull(controller) {
      const step = steps[index++];
      if (!step) {
        controller.close();
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, step.delayMs));
      if (!cancelled) controller.enqueue(encoder.encode(encodeSse(step.envelope)));
    },
    cancel() {
      cancelled = true;
    },
  });
  return new Response(stream, { headers: { "Content-Type": "text/event-stream; charset=utf-8" } });
}

export async function* parseSseResponse(response: Response): AsyncGenerator<SseEnvelope> {
  if (!response.ok || !response.body) {
    throw new Error("SSE bağlantısı kurulamadı (" + response.status + ").");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";

      for (const frame of frames) {
        const lines = frame.split(/\r?\n/);
        const id = lines.find((line) => line.startsWith("id:"))?.slice(3).trim();
        const eventName = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
        const event = streamEventNames.find((name) => name === eventName);
        const retry = lines.find((line) => line.startsWith("retry:"))?.slice(6).trim();
        const json = lines
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).replace(/^ /, ""))
          .join("\n");
        if (!id || !event || !json) continue;
        const parsed = JSON.parse(json) as SseEnvelope["data"] & { timestamp?: string };
        const { timestamp, ...data } = parsed;
        yield {
          id,
          event,
          data,
          timestamp: timestamp ?? new Date().toISOString(),
          ...(retry && /^\d+$/.test(retry) ? { retry: Number(retry) } : {}),
        };
      }

      if (done) return;
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

async function* streamRequest(
  endpoint: string,
  init: RequestInit,
  mockSteps?: () => MockStreamStep[],
): AsyncGenerator<SseEnvelope> {
  if (USE_MOCK_API && !mockSteps) throw new Error("Bu işlem için backend bağlantısı gerekli.");
  const response = USE_MOCK_API && mockSteps ? createMockSseResponse(mockSteps()) : await request(endpoint, init);
  let completed = false;
  for await (const event of parseSseResponse(response)) {
    yield event;
    if (event.event === "stream.error") {
      throw new Error(event.data.message ?? "İşlem tamamlanamadı.");
    }
    if (event.event === "stream.completed") completed = true;
  }
  if (!completed) throw new Error("Bağlantı işlem tamamlanmadan kesildi.");
}

function mockOpportunities(): Opportunity[] {
  return opportunities.map((opportunity) => {
    const product = products.find(({ id }) => id === opportunity.productId)!;
    const delta = marketDeviation(product.history[0], product.history.at(-1)!, product.monthlyQuantity);
    return { ...opportunity, ...delta };
  });
}

function mockOpportunity(id: string, savedOffer?: Offer): OpportunityDetail | undefined {
  const opportunity = mockOpportunities().find((item) => item.id === id);
  if (!opportunity) return undefined;
  const product = products.find((item) => item.id === opportunity.productId)!;
  const selectedOffers = id === "sut" ? offers.filter((offer) => offer.id !== "offer-c") : [];
  if (savedOffer) selectedOffers.push(savedOffer);
  const comparison = compareOffers(product.monthlyQuantity, selectedOffers);
  return structuredClone({
    opportunity,
    suppliers: suppliers[id] ?? [],
    offers: selectedOffers.map((offer) => ({
      ...offer,
      isRecommended: offer.id === comparison.recommendedOfferId || undefined,
    })),
    unit: product.unit,
    comparison,
  });
}

function mockVoiceStream(id: string): MockStreamStep[] {
  const timestamp = new Date().toISOString();
  if (id !== "sut") {
    return [{
      delayMs: 200,
      envelope: { id: "voice-error", timestamp, event: "stream.error", data: { message: "Sesli örnek yalnızca süt fırsatı için hazır." } },
    }];
  }
  const { supplier, unitPrice, minimumOrder, shipping, payment } = offers.find((offer) => offer.id === "offer-c")!;
  const offer: OfferDraft = {
    id: "offer-c",
    transcript: "Anadolu Çiftlik litresi 11 liradan, en az 100 litre, nakliye dahil, 30 gün vade teklif etti.",
    offer: { supplier, unitPrice, minimumOrder, shipping, payment },
  };
  return [
    { delayMs: 180, envelope: { id: "voice-1", event: "stream.started", timestamp, data: { message: "Sesli teklif alındı" } } },
    { delayMs: 650, envelope: { id: "voice-2", event: "progress", timestamp, data: { actor: "Voice Agent", message: "Ses metne dönüştürülüyor", progress: 40 } } },
    { delayMs: 550, envelope: { id: "voice-3", event: "review.required", timestamp, data: { actor: "Procurement Agent", message: "Teklif alanları onayınıza hazır", offer } } },
    { delayMs: 200, envelope: { id: "voice-4", event: "stream.completed", timestamp, data: { message: "Sesli teklif yapılandırıldı" } } },
  ];
}

export const api = {
  status: {
    async get(init?: RequestInit): Promise<{ mode: BackendMode }> {
      if (USE_MOCK_API) return { mode: "demo" };
      return jsonRequest(API_ENDPOINTS.health, init);
    },
  },
  overview: {
    async get(init?: RequestInit): Promise<OverviewData> {
      if (!USE_MOCK_API) return jsonRequest(API_ENDPOINTS.overview, init);
      return structuredClone({
        monthlySpend,
        products,
        opportunities: mockOpportunities(),
        activity: initialActivity,
        realizedSaving: overviewData.realizedSaving,
        referenceOverspend: overviewData.referenceOverspend,
        mode: "demo",
        invoiceCount: 0,
      });
    },
  },
  products: {
    async list(init?: RequestInit): Promise<Product[]> {
      if (!USE_MOCK_API) return jsonRequest(API_ENDPOINTS.products, init);
      return structuredClone(products);
    },
    async get(id: string, init?: RequestInit): Promise<Product | undefined> {
      if (!USE_MOCK_API) return readOne(API_ENDPOINTS.products, id, init);
      return structuredClone(products.find((product) => product.id === id));
    },
  },
  opportunities: {
    async list(): Promise<Opportunity[]> {
      if (!USE_MOCK_API) return jsonRequest(API_ENDPOINTS.opportunities);
      return mockOpportunities();
    },
    async get(id: string): Promise<OpportunityDetail | undefined> {
      if (!USE_MOCK_API) return readOne(API_ENDPOINTS.opportunities, id);
      return mockOpportunity(id);
    },
    transcribeOffer(id: string, file?: File) {
      return streamRequest(API_ENDPOINTS.offerTranscribe(id), uploadBody(file), () => mockVoiceStream(id));
    },
    async saveOffer(id: string, draft: SaveOfferRequest): Promise<OpportunityDetail> {
      if (!USE_MOCK_API) return jsonRequest(API_ENDPOINTS.offerSave(id), jsonBody(draft));
      const detail = mockOpportunity(id, {
        ...draft.offer,
        id: draft.id,
        tag: "Teklif C",
        source: "Sizin girişiniz · sesli",
      });
      if (!detail) throw new Error("Fırsat bulunamadı.");
      return detail;
    },
  },
  invoice: {
    async list(init?: RequestInit): Promise<InvoiceRecord[]> {
      if (USE_MOCK_API) return [];
      return jsonRequest(API_ENDPOINTS.invoiceSave, init);
    },
    analyze(file?: File) {
      return streamRequest(API_ENDPOINTS.invoiceAnalyze, uploadBody(file), () => invoiceAnalysisStream);
    },
    analyzeSynthetic() {
      return streamRequest(API_ENDPOINTS.invoiceAnalyzeSynthetic, { method: "POST" });
    },
    save(payload: InvoiceRecord) {
      return streamRequest(API_ENDPOINTS.invoiceSave, jsonBody(payload), () => invoiceSaveStream);
    },
  },
  expert: {
    stream(question: string) {
      return streamRequest(API_ENDPOINTS.expertStream, jsonBody({ question }), () => createExpertStream(question));
    },
  },
  privacy: {
    async get(init?: RequestInit): Promise<PrivacyData> {
      if (!USE_MOCK_API) return jsonRequest(API_ENDPOINTS.privacy, init);
      return structuredClone({ layers: sourceLayers, audit: auditRecords });
    },
  },
};

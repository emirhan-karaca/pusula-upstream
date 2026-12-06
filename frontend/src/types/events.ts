import type { ActivityStatus, ExpertAnswer, InvoiceRecord, OfferDraft } from "@/types/domain";

export const streamEventNames = [
  "stream.started",
  "progress",
  "agent.message",
  "review.required",
  "firewall.verdict",
  "stream.completed",
  "stream.error",
] as const;

export type StreamEventName = (typeof streamEventNames)[number];

export interface StreamData {
  message?: string;
  actor?: string;
  tool?: string;
  model?: string;
  progress?: number;
  status?: ActivityStatus;
  jobId?: string;
  invoice?: InvoiceRecord;
  offer?: OfferDraft;
  allowed?: boolean;
  answer?: ExpertAnswer;
}

export interface SseEnvelope<T = StreamData> {
  id: string;
  event: StreamEventName;
  data: T;
  timestamp: string;
  retry?: number;
}

export interface MockStreamStep<T = StreamData> {
  delayMs: number;
  envelope: SseEnvelope<T>;
}

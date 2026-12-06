"use client";

import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { z } from "zod";
import { read } from "./api";
import { subscribeCampaign } from "./campaign-events";
import { useIndustrial } from "./context";
import { campaignPath, decisionSchema } from "./decision-api";
import { candidateSchema } from "./components/discovered-suppliers";
import { threadSchema, type Thread } from "./components/outreach-records";
import type { Scope } from "./components/outreach-approval";

export const campaignStates = {
  draft: "Taslak", awaiting_approval: "Onay bekliyor", approved: "Onaylandı",
  running: "Çalışıyor", paused: "Duraklatıldı", reapproval_required: "Yeni onay gerekiyor",
  ready_for_evaluation: "Değerlendirmeye hazır", cancelled: "İptal edildi", failed: "İşlem başarısız", completed: "Tamamlandı",
} as const;
export const campaignSchema = z.object({
  id: z.string(), version: z.number().int(), revision: z.number().int(), cursor: z.number().int(),
  status: z.enum(Object.keys(campaignStates) as [keyof typeof campaignStates, ...(keyof typeof campaignStates)[]]),
  canManage: z.boolean(), snapshot: z.string().regex(/^[0-9a-f]{64}$/),
  parameters: z.object({
    material: z.string(), quantity: z.string(), deadline: z.iso.date(), suppliers: z.string().array(),
    recipients: z.string().array(), specification: z.string(), certificate: z.string(), confidence: z.string().nullable(),
  }),
});
const operations = z.object({
  campaign: campaignSchema, directory: candidateSchema.array(), conversations: threadSchema.array(),
  decision: decisionSchema, scope: z.enum(["internal", "discovery", "outreach"]).nullable(),
});
export type Operations = z.infer<typeof operations>;
type Command = { action: "approve"; maxTasks: 1 } |
  { action: "approve_discovery" | "start" | "pause" | "resume" | "revoke" | "cancel" | "submit" | "complete" } | Scope;
type Resolution = "closed" | "new_approval" | "taken_over";

type Agent = {
  id?: string; value?: Operations; error: string; busy: boolean;
  choose: (id: string) => void; reload: () => void;
  command: (command: Command, start?: boolean) => Promise<boolean>;
  resolve: (thread: string, resolution: Resolution) => Promise<boolean>;
};
const Context = createContext<Agent | null>(null);

const message = (err: unknown) => err instanceof Error && err.name !== "ZodError" ? err.message : "Kampanya verisi okunamadı.";

export function CampaignAgent({ children }: { children: ReactNode }) {
  const { mode, data, apiBase, refresh } = useIndustrial();
  const baseId = mode === "api" && data?.foundation?.dataset === "synthetic" ? data.rfq.id : undefined;
  const [selection, select] = useState<{ baseId?: string; id: string }>();
  const id = selection?.baseId === baseId ? selection?.id ?? baseId : baseId;
  const [result, setResult] = useState<Operations>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [generation, invalidate] = useState(0);
  const occupied = useRef(false);
  const value = result?.campaign.id === id ? result : undefined;

  useEffect(() => {
    if (!id) return;
    const path = campaignPath(id);
    const controller = new AbortController();
    let detach: (() => void) | undefined;
    async function load(signal: AbortSignal) {
      const next = operations.parse(await read(path + "/operations", { signal }, apiBase));
      if (!signal.aborted) {
        setResult(previous => previous?.campaign.id === next.campaign.id && previous.campaign.cursor > next.campaign.cursor ? previous : next);
        setError("");
      }
      return next;
    }
    void load(controller.signal).then(next => {
      if (controller.signal.aborted) return;
      const milestones = (record: Operations) => [
        record.campaign.status, record.scope,
        record.conversations.some(t => t.messages.some(m => m.sender === "buyer")),
        record.conversations.some(t => !!lastReply(t)),
        unresolvedInterventions(record).length,
      ].join(":");
      let milestone = milestones(next);
      detach = subscribeCampaign(path, next.campaign.cursor, apiBase, loadEvent, err => setError(message(err)));
      async function loadEvent(signal: AbortSignal) {
        await new Promise(resolve => setTimeout(resolve, 700));
        if (signal.aborted) return;
        const current = await load(signal);
        if (milestones(current) !== milestone) {
          milestone = milestones(current);
          void refresh();
        }
      }
    }).catch(err => { if (!controller.signal.aborted) setError(message(err)); });
    return () => { controller.abort(); detach?.(); };
  }, [apiBase, id, generation, refresh]);

  async function transact(path: string, payload: object, startAfter = false) {
    if (!id || !value || occupied.current) return false;
    occupied.current = true;
    setBusy(true);
    setError("");
    const post = async (route: string, body: object) => campaignSchema.parse(await read(campaignPath(id) + route, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID() },
      body: JSON.stringify(body),
    }, apiBase));
    try {
      const next = await post(path, payload);
      if (startAfter && next.status === "approved") {
        await post("/commands", { expectedVersion: next.version, command: { action: "start" } });
      }
      void refresh();
      invalidate(n => n + 1);
      return true;
    } catch (err) {
      setError(message(err));
      return false;
    } finally { occupied.current = false; setBusy(false); }
  }

  return <Context.Provider value={{
    id, value, error, busy,
    choose: id => { if (!occupied.current) { setError(""); select({ baseId, id }); } },
    reload: () => invalidate(n => n + 1),
    command: (command, start) => transact("/commands", {
      expectedVersion: value?.campaign.version,
      command: command.action.startsWith("approve") ? { ...command, snapshot: value?.campaign.snapshot } : command,
    }, start),
    resolve: (thread, resolution) => transact("/reviews/" + encodeURIComponent(thread) + "/resolve", {
      expectedVersion: value?.campaign.version, resolution,
    }),
  }}>{children}</Context.Provider>;
}

export function useCampaignAgent() {
  const context = useContext(Context);
  if (!context) throw new Error("Campaign context missing");
  return context;
}

export const lastReply = (thread: Thread) => thread.messages.findLast(message => message.sender === "supplier");
export const unresolvedInterventions = (value?: Operations) =>
  value?.conversations.filter(thread => thread.review && !thread.review.resolution &&
    !value.decision.offers.some(offer => offer.id === thread.id && offer.status === "excluded")) ?? [];
const waiting = new Set(["pending_contact", "awaiting_response", "response_received", "follow_up_required", "delivery_unknown"]);
export function threadIsActive(thread: Thread) { return waiting.has(thread.status); }

export function campaignCounts(value?: Operations) {
  const rows = value?.conversations ?? [];
  const offers = value?.decision.offers ?? [];
  return {
    selected: rows.length,
    sent: rows.filter(t => t.messages.some(m => m.sender === "buyer" && ["acknowledged", "reconciled"].includes(m.delivery_status))).length,
    answered: rows.filter(t => !!lastReply(t)).length,
    discovered: value?.directory.filter(c => c.contact_eligible).length ?? 0,
    stock: offers.filter(o => o.requirements.stock === true).length,
    technical: offers.filter(o => o.requirements.technical === true && o.requirements.certificate === true).length,
    commercial: offers.filter(o => o.requirements.commercial === true).length,
    delivery: offers.filter(o => o.requirements.delivery === true).length,
    ready: value?.decision.ranked.length ?? 0,
    active: rows.filter(threadIsActive).length,
  };
}

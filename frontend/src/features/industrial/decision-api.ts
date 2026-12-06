import { z } from "zod";
import { endpoints, read } from "./api";
import { priorities } from "./format";
import { supplierDisplayName } from "./supplier-display";

export const profiles = ["urgent", "cost", "cash"] as const;
export type DecisionProfile = (typeof profiles)[number];
export const strategies = priorities;
export const factors = {
  price: "KDV dahil maliyet", delivery: "Teslim süresi", quality: "Kalite",
  reliability: "Zamanında teslimat", payment: "Ödeme koşulları",
};
const evidence = z.object({
  value: z.string().nullable(),
  status: z.enum(["unknown", "reported", "verified", "conflicting", "human_reviewed"]),
  message_id: z.string().uuid(),
  source_type: z.enum(["message", "image", "audio"]),
});
const amount = z.object({
  quantity: z.string(), unit_price: z.string(), list_subtotal: z.string(), discount: z.string(),
  subtotal: z.string(), freight: z.string(), taxable: z.string(), vat_rate: z.string(), tax: z.string(), total: z.string(),
});
const source = z.object({
  id: z.string().uuid(), body: z.string(), created_at: z.string(),
  mime: z.enum(["image/png", "audio/wav"]).nullable(), transcript: z.string().nullable(),
});
const offer = z.object({
  id: z.string().uuid(), supplier: z.string(), supplier_id: z.string(), status: z.enum(["eligible", "review", "excluded"]),
  source_message: z.string().uuid().nullable(), version: z.number().int(),
  technical_status: z.string().nullable(), certificate: z.boolean().nullable(),
  catalog_source: z.string().nullable(), catalog_as_of: z.string().nullable(),
  history: z.object({
    id: z.string(), source: z.string(), period_start: z.string(), period_end: z.string(), orders: z.number().int(),
    defect_percent: z.string().nullable(), on_time_percent: z.string().nullable(),
  }).nullable(),
  review_allowed: z.boolean(), review_reason: z.string().nullable(),
  fields: z.record(z.string(), evidence), original_fields: z.record(z.string(), evidence),
  sources: source.array(), excluded: z.string().array(), unresolved: z.string().array(),
  amounts: amount.nullable(), lead_days: z.number().int().nullable(), payment_days: z.string().nullable(),
  deposit_percent: z.string().nullable(), factors: z.record(z.string(), z.string().nullable()),
  score_lower: z.string().nullable(), score_upper: z.string().nullable(),
  requirements: z.object({
    technical: z.boolean().nullable(), stock: z.boolean().nullable(), commercial: z.boolean().nullable(),
    delivery: z.boolean().nullable(), certificate: z.boolean().nullable(),
  }),
  contributions: z.record(z.string(), z.string()),
}).transform((value) => ({ ...value, supplier: supplierDisplayName(value.supplier) }));
export const decisionSchema = z.object({
  token: z.string(), status: z.string(), revision: z.number().int(), cursor: z.number().int(), quantity: z.string(), deadline: z.string(),
  as_of: z.string(), sku: z.string(), unit: z.string(), specification: z.string(), certificate: z.string(),
  profile: z.enum(profiles), weights: z.record(z.string(), z.number()), can_manage: z.boolean(),
  offers: offer.array(), ranked: z.string().uuid().array(), recommended: z.string().uuid().nullable(),
  provisional: z.boolean(),
  comparison: z.string().nullable(), cost_difference: z.string().nullable(),
  depletion_date: z.string().nullable(), delivery_buffer_days: z.number().int().nullable(),
  draft: z.object({
    id: z.string().uuid(), created_at: z.string(), status: z.literal("draft"),
    profile: z.enum(profiles), selected: offer, quantity: z.string(), total: z.string(),
  }).nullable(),
});

export type Decision = z.infer<typeof decisionSchema>;
export type DecisionOffer = z.infer<typeof offer>;
type Review = { edits: Record<string, string>; reason: string };
export const campaignPath = (campaign: string) => endpoints.campaigns + "/" + encodeURIComponent(campaign);

export async function getDecision(campaign: string, profile: DecisionProfile, base?: string, signal?: AbortSignal) {
  return decisionSchema.parse(await read(campaignPath(campaign) + "/decision?profile=" + profile, { signal }, base));
}
export async function saveDecision(campaign: string, current: Decision, offer: DecisionOffer, key: string, review?: Review, base?: string) {
  const body = { profile: current.profile, offer: offer.id, token: current.token, confirmed: true, ...review };
  return decisionSchema.parse(await read(campaignPath(campaign) + (review ? "/decision/review" : "/decision/draft"), {
    method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": key }, body: JSON.stringify(body),
  }, base));
}

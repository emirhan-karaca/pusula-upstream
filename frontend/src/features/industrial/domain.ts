import { z } from "zod";

const id = z.string().min(1);
const amount = z.number().nonnegative();
const cents = z.int().nonnegative();
const date = z.iso.date();
const unit = z.enum(["adet", "ton", "m"]);
export const profile = z.enum(["urgent", "cost", "cash"]);
export const outcome = z.enum([
  "pending",
  "short",
  "weak",
  "deliv",
  "human",
  "terms",
  "tech",
  "stock",
  "noreply",
]);
const arrival = z.object({ date, quantity: amount, source: id });
const movement = z.object({
  id,
  materialId: id,
  date,
  quantity: z.number(),
  source: id,
  kind: z.enum(["consumption", "receipt", "adjustment"]).optional(),
});
const stock = z.object({
  onHand: amount,
  daily: amount.nullable(),
  physical: amount.optional(),
  reserved: amount.optional(),
  safety: amount,
  leadDays: z.int().positive(),
  leadUnit: z.enum(["calendar", "business"]).optional(),
  incoming: z.array(arrival),
});
const material = z.object({
  id,
  sku: id,
  name: id,
  category: id,
  unit,
  incumbentId: id,
  line: id,
  specification: id.optional(),
  source: id.optional(),
  updatedAt: z.iso.datetime({ offset: true }).optional(),
  stock,
  previousPrice: cents,
  currentPrice: cents,
  forecast: z.object({
    baseDays: amount.nullable(),
    coverDays: amount.nullable(),
    safetyDays: amount.nullable(),
    reorderPoint: amount.nullable(),
    reorderDate: date.nullable(),
    outDate: date.nullable(),
    physicalOutDate: date.nullable().optional(),
    suggested: amount.nullable(),
    lowDays: amount.nullable(),
    highDays: amount.nullable(),
    asOf: date.optional(),
    safetyDate: date.nullable().optional(),
    leadDate: date.optional(),
    leadCalendarDays: z.int().positive().optional(),
    confidence: z.enum(["normal", "low", "insufficient"]).optional(),
    historyDays: cents.optional(),
    method: id.nullable().optional(),
    weekly: amount.nullable().optional(),
    level: z.enum(["critical", "late", "watch", "ok", "unknown"]),
    points: z.array(z.object({ date, expected: amount, lower: amount, upper: amount })),
  }),
});
const history = z.object({
  since: id,
  orders: cents,
  onTime: amount.nullable(),
  defects: amount.nullable(),
  lead: id,
  spend: cents,
  returns: id,
  offers: cents,
  contact: id,
  note: z.string(),
});
const supplier = z.object({ id, name: id, city: id, category: id, channel: id, history: history.nullable(),
  concentration: z.object({ materialId: id, percent: z.number().min(0).max(100) }).nullish() });
const conversation = z.object({
  supplierId: id,
  status: outcome,
  missing: z.array(id),
  handoff: z.enum(["taken", "closed"]).nullable(),
  messages: z.array(z.object({ sender: z.enum(["buyer", "supplier"]), at: id, text: id })),
});
const quote = z.object({
  id,
  supplierId: id,
  materialId: id,
  reference: id,
  source: id,
  price: cents,
  freight: cents,
  currency: z.literal("TRY"),
  available: amount,
  lead: z.int().positive(),
  leadUnit: z.enum(["calendar", "business"]),
  deliveryDate: date,
  minimum: amount,
  paymentDays: cents,
  payment: id,
  technical: z.boolean().nullable(),
  certified: z.boolean().nullable(),
  warranty: id,
  returns: id,
  onTime: amount.nullable(),
  defects: amount.nullable(),
  net: cents,
});
const scored = z.object({
  quoteId: id,
  lower: amount,
  upper: amount,
  contributions: z.array(amount.nullable()),
});
const decision = z.object({
  profile,
  weights: z.array(amount).length(5),
  ranking: z.array(scored),
  recommendedId: id.nullable(),
  requestedInfo: z.array(id),
});
const draft = z.object({
  id,
  quoteId: id,
  supplierId: id,
  materialId: id,
  quantity: amount,
  unitPrice: cents,
  freight: cents,
  subtotal: cents,
  vatRate: amount,
  tax: cents,
  total: cents,
  currency: z.literal("TRY"),
  deliveryDate: date,
  payment: id,
  reference: id,
  status: z.enum(["draft", "ordered", "received"]),
});
const rfq = z.object({
  id,
  materialId: id,
  quantity: amount,
  deadline: date,
  destination: id,
  requiredCertificate: id,
  specification: id,
  candidates: z.array(id),
  status: z.enum(["draft", "awaiting_approval", "approved", "running", "paused", "reapproval_required", "ready_for_evaluation", "cancelled", "failed", "completed"]),
  cursor: z.number().int().nonnegative().optional(),
  conversations: z.array(conversation),
});
export const documentLine = z.object({
  raw: id,
  name: id,
  quantity: z.number().positive(),
  unit,
  unitPrice: cents,
  expectedPrice: cents.nullable(),
});
const document = z.object({
  id,
  kind: id,
  source: id,
  reference: id,
  date,
  status: z.enum(["available", "review", "approved"]),
  note: z.string(),
  transcript: z.string().nullable(),
  fields: z.array(z.tuple([id, id])),
  lines: z.array(documentLine),
});
const erp = z.object({
  name: id,
  status: z.enum(["connected", "disconnected", "error"]),
  lastSync: z.iso.datetime({ offset: true }).nullable(),
  schedule: z.array(id),
  readOnly: z.boolean(),
  movementCount: cents,
  purchaseCount: cents,
  warnings: z.array(id),
  planned: z.array(id),
});
const risk = z.object({
  id,
  kind: id,
  title: id,
  body: id,
  severity: z.enum(["warning", "info"]),
  actions: z.array(id),
  resolution: z.string().nullable(),
});
const purchase = z.object({
  id,
  date,
  supplierId: id,
  materialId: id,
  quantity: amount,
  price: cents,
  total: cents,
  source: id,
  comparison: z.object({
    orderId: id,
    baselineId: id,
    baselineUnitPrice: cents,
    freight: cents,
    capture: z.enum(["invoice", "voice"]),
  }).optional(),
});
const activity = z.object({
  id,
  time: id,
  occurredAt: z.string().optional(),
  text: id,
  kind: z.enum(["done", "work", "need", "info"]),
  screen: id,
});
export const issueSchema = z.object({ code: id, row: z.int().positive().nullish(), field: id.nullish() });
const connectionStatus = z.object({
  id: z.enum(["synthetic", "excel_csv", "erp_live"]),
  status: z.enum(["connected", "disconnected", "error"]),
  lastSync: z.iso.datetime({ offset: true }).nullable(),
  lastAttempt: z.iso.datetime({ offset: true }).nullable(),
  report: z.object({ changes: z.record(z.string(), cents), issues: z.array(issueSchema), elapsedMs: cents }),
});
const foundation = z.object({
  outreach: z.object({ conversations: z.number().int(), sent: z.number().int(), answered: z.number().int(),
    ready: z.number().int(), openReviews: z.number().int() }).optional(),
  dataset: z.enum(["synthetic", "live"]),
  canSync: z.boolean(),
  connections: z.array(connectionStatus),
  recommendations: z.array(
    z.object({
      id,
      materialId: id,
      kind: id,
      source: id,
      level: z.enum(["critical", "warning"]),
      action: id,
      reason: id,
      createdAt: z.iso.datetime({ offset: true }),
      updatedAt: z.iso.datetime({ offset: true }),
    }),
  ),
});
export const workspaceSchema = z.object({
  schemaVersion: z.literal(2),
  revision: cents,
  asOf: date,
  updatedAt: z.iso.datetime({ offset: true }),
  reporting: z.object({ priceFrom: date, priceTo: date, historyMonths: z.int().positive() }),
  company: z.object({ name: id, location: id, buyer: id, greeting: id }),
  materials: z.array(material).nonempty(),
  movements: z.array(movement),
  suppliers: z.array(supplier),
  rfq,
  quotes: z.array(quote),
  decision,
  order: draft.nullable(),
  documents: z.array(document),
  risks: z.array(risk),
  purchases: z.array(purchase),
  erp,
  activity: z.array(activity),
  savings: z.object({ realized: cents, potentialMonthly: cents, source: id }),
  opportunity: z.object({ rfq, quotes: z.array(quote), decision, order: draft.nullable() }).optional(),
  foundation: foundation.optional(),
});
export type Workspace = z.infer<typeof workspaceSchema>;
export type Material = z.infer<typeof material>;
export type Stock = z.infer<typeof stock>;
export type StockMovement = z.infer<typeof movement>;
export type Supplier = z.infer<typeof supplier>;
export type Rfq = z.infer<typeof rfq>;
export type Conversation = z.infer<typeof conversation>;
export type Quote = z.infer<typeof quote>;
export type Decision = z.infer<typeof decision>;
export type PurchaseDraft = z.infer<typeof draft>;
export type IndustrialDocument = z.infer<typeof document>;
export type DocumentLine = z.infer<typeof documentLine>;
export type ErpConnection = z.infer<typeof erp>;
export type Profile = z.infer<typeof profile>;
export type Outcome = z.infer<typeof outcome>;
export type Mode = "mock" | "api";

export type Command =
  | { type: "authorize"; rfqId: string }
  | { type: "demo-start-opportunity" }
  | { type: "demo-record-purchase"; orderId: string; capture: "invoice" | "voice"; quantity: number; unitPrice: number; freight: number }
  | { type: "handoff"; supplierId: string; choice: "taken" | "closed" }
  | { type: "priority"; profile: Profile }
  | { type: "request-info"; quoteId: string }
  | { type: "draft"; quoteId: string }
  | { type: "order"; draftId: string; quoteId: string }
  | { type: "review-document"; documentId: string }
  | { type: "approve-document"; documentId: string; lines: DocumentLine[]; checked: boolean }
  | { type: "resolve-risk"; riskId: string; choice: string }
  | { type: "sync" }
  | { type: "demo-step" | "demo-finish" | "demo-import" | "demo-reset" };
export interface IndustrialProvider {
  load(): Promise<Workspace>;
  execute(command: Command, revision: number, flow?: "opportunity"): Promise<Workspace>;
}

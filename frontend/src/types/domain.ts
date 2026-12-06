export type ProductStatus = "signal" | "realized" | "aligned" | "no-index";

export type ActivityStatus = "success" | "blocked" | "working" | "info" | "error";

export interface ProductMonth {
  month: string;
  price: number;
  index?: number;
}

export interface Product {
  id: string;
  name: string;
  shortName: string;
  specification: string;
  unit: string;
  unitLabel: string;
  monthlyQuantity: number;
  supplier: string;
  status: ProductStatus;
  statusLabel: string;
  history: ProductMonth[];
  referenceName?: string;
  referencePrice?: number;
  monthlyDeviation?: number;
  realizedSaving?: number;
}

export interface Opportunity {
  id: string;
  productId: string;
  productName: string;
  specification: string;
  state: string;
  deviationPercent: number;
  deviationAmount: number;
  currentPrice: number;
  expectedPrice: number;
  explanation: string;
}

export interface Supplier {
  id: string;
  name: string;
  category: string;
  region: string;
  fit: string;
  source: string;
}

export interface Offer {
  id: string;
  tag: string;
  supplier: string;
  source: string;
  unitPrice: number;
  minimumOrder: number;
  shipping: number;
  payment: string;
  isCurrent?: boolean;
  isRecommended?: boolean;
}

export interface ActivityEvent {
  id: string;
  actor: string;
  tool?: string;
  model?: string;
  message: string;
  time: string;
  status: ActivityStatus;
}

export interface InvoiceLine {
  id: string;
  rawName?: string | null;
  name?: string | null;
  quantity?: number | null;
  quantityLabel?: string | null;
  unit?: string | null;
  unitPrice?: number | null;
  normalizedPrice?: string | null;
  total?: number | null;
  confidence?: number | null;
  needsReview?: boolean;
  isNew?: boolean;
}

export interface InvoiceIssue {
  field: "supplier" | "date" | "invoiceNumber" | "currency" | "subtotal" | "taxTotal"
    | "discountTotal" | "total" | "name" | "quantity" | "unit" | "unitPrice" | "lineTotal" | "scale";
  message: string;
  blocking: boolean;
  lineId?: string;
}

export interface InvoiceRecord {
  id: string;
  invoiceNumber?: string | null;
  supplier?: string | null;
  date?: string | null;
  currency?: "TRY" | "USD" | "EUR" | "GBP" | null;
  total?: number | null;
  subtotal?: number | null;
  taxTotal?: number | null;
  discountTotal?: number | null;
  computedSubtotal?: number | null;
  issues?: InvoiceIssue[];
  maskedFields: string[];
  lines: InvoiceLine[];
}

export interface MonthlySpend {
  month: string;
  value: number;
}

export interface SourceLayer {
  id: string;
  title: string;
  description: string;
  state: "open" | "closed";
}

export interface AuditRecord {
  id: string;
  action: string;
  source: string;
  time: string;
  result: "allowed" | "blocked";
}

export interface ExpertAnswer {
  text: string;
  sourceStamp: string;
  blocked?: boolean;
  alternative?: string;
}

export interface ChatMessage {
  id: string;
  role: "assistant" | "user" | "firewall";
  text: string;
  sourceStamp?: string;
  blocked?: boolean;
  alternative?: string;
}

export type OfferInput = Pick<Offer, "supplier" | "unitPrice" | "minimumOrder" | "shipping" | "payment">;

export interface OfferDraft {
  id: string;
  transcript: string;
  offer: OfferInput;
}

export type SaveOfferRequest = Pick<OfferDraft, "id" | "offer">;

export interface OfferTotal {
  offerId: string;
  monthlyTotal: number;
  comparable: boolean;
}

export interface OfferComparison {
  monthlyQuantity: number;
  totals: OfferTotal[];
  recommendedOfferId?: string;
  potentialSavingMonthly?: number;
  potentialSavingYearly?: number;
}

export interface OpportunityDetail {
  opportunity: Opportunity;
  suppliers: Supplier[];
  offers: Offer[];
  unit: string;
  comparison: OfferComparison;
}

export type BackendMode = "demo" | "synthetic" | "live";

export interface OverviewData {
  monthlySpend: MonthlySpend[];
  products: Product[];
  opportunities: Opportunity[];
  activity: ActivityEvent[];
  potentialSavingMonthly?: number;
  potentialSavingYearly?: number;
  realizedSaving: number;
  referenceOverspend: number;
  mode: BackendMode;
  invoiceCount: number;
}

export interface PrivacyData {
  layers: SourceLayer[];
  audit: AuditRecord[];
}

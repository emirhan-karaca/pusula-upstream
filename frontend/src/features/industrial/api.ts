import { z } from "zod";
import { issueSchema, workspaceSchema, type IndustrialProvider, type Workspace } from "./domain";

export const endpoints = {
  workspace: "/api/v2/industrial/workspace",
  commands: "/api/v2/industrial/commands",
  campaigns: "/api/v2/industrial/campaigns",
  login: "/api/v2/industrial/session",
  logout: "/api/v2/industrial/session/end",
  importFile: "/api/v2/industrial/erp/import",
  invoices: "/api/v1/invoices",
} as const;
export function url(path: string, base?: string) {
  const root = base === "/" ? new URL(location.origin)
    : new URL(base ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000");
  if (
    ["localhost", "127.0.0.1"].includes(root.hostname) &&
    ["localhost", "127.0.0.1"].includes(location.hostname)
  )
    root.hostname = location.hostname;
  return new URL(path, root).href;
}
async function request(path: string, init: RequestInit = {}, base?: string) {
  const response = await fetch(url(path, base), {
    ...init,
    credentials: "include",
    cache: "no-store",
    signal: init.signal ?? AbortSignal.timeout(15000),
  });
  if (response.status === 404 || response.status === 501)
    throw new Error("Bu iş akışı için backend bağlantısı henüz hazır değil.");
  if (response.status === 401) {
    const error = new Error(
      path === endpoints.login ? "Kullanıcı adı veya parola geçersiz." : "Endüstriyel oturum açın.",
    );
    error.name = "IndustrialLoginRequired";
    throw error;
  }
  if (response.status === 403) {
    const error = new Error("Bu çalışma alanına erişim yetkiniz yok.");
    error.name = "WorkspaceAccessDenied";
    throw error;
  }
  if (response.status === 409) throw new Error("Kayıt değişti. Yenileyip kararı yeniden inceleyin.");
  if (response.status === 413) throw new Error("ERP dosyası 1 MiB sınırını aşıyor.");
  if (response.status === 429) throw new Error("İstek sınırına ulaşıldı. Bir dakika sonra tekrar deneyin.");
  if (response.status === 422) {
    const payload: unknown = await response.json().catch(() => null);
    const rejected = z
      .object({ detail: z.object({ code: z.literal("erp_rejected"), issues: z.array(issueSchema) }) })
      .safeParse(payload);
    if (rejected.success) {
      const error = new Error("ERP verisi doğrulanamadı. Ayrıntıları ERP entegrasyonunda inceleyin.");
      error.name = "ErpRejected";
      throw error;
    }
  }
  if (!response.ok) throw new Error("Backend işlemi tamamlayamadı (HTTP " + response.status + ").");
  return response;
}

export async function read(path: string, init?: RequestInit, base?: string) {
  const response = await request(path, init, base);
  try {
    return (await response.json()) as unknown;
  } catch {
    throw new Error("Backend okunabilir bir JSON yanıtı döndürmedi.");
  }
}
const envelope = z.object({ source: z.literal("api"), workspace: workspaceSchema.nullable() });
async function snapshot(path: string, init?: RequestInit, base?: string): Promise<Workspace> {
  const result = envelope.safeParse(await read(path, init, base));
  if (!result.success) throw new Error("Backend yanıtı endüstriyel veri sözleşmesiyle eşleşmiyor.");
  const w = result.data.workspace;
  if (!w) throw new Error("Bu çalışma alanında endüstriyel kampanya bulunmuyor.");
  const order = w.order;
  const chosen = order && w.quotes.find((q) => q.id === order.quoteId);
  if (
    !w.materials.some((m) => m.id === w.rfq.materialId) ||
    w.decision.ranking.some((r) => !w.quotes.some((q) => q.id === r.quoteId)) ||
    (w.decision.recommendedId && !w.decision.ranking.some((r) => r.quoteId === w.decision.recommendedId)) ||
    w.quotes.some(
      (q) =>
        q.materialId !== w.rfq.materialId ||
        !w.rfq.candidates.includes(q.supplierId) ||
        !w.suppliers.some((s) => s.id === q.supplierId) ||
        q.net !== Math.round(q.price * w.rfq.quantity) + q.freight,
    ) ||
    (order &&
      (!chosen ||
        chosen.supplierId !== order.supplierId ||
        chosen.materialId !== order.materialId ||
        chosen.price !== order.unitPrice ||
        chosen.freight !== order.freight ||
        w.rfq.quantity !== order.quantity ||
        order.subtotal !== Math.round(order.unitPrice * order.quantity) ||
        order.tax !== Math.round(((order.subtotal + order.freight) * order.vatRate) / 100) ||
        order.total !== order.subtotal + order.freight + order.tax))
  )
    throw new Error("Backend kayıtlarının ilişkileri doğrulanamadı.");
  return w;
}
export type ApiProvider = IndustrialProvider & {
  signIn(username: string, password: string): Promise<void>;
  signOut(): Promise<void>;
  importFile(file: File, revision: number): Promise<Workspace>;
};
export function createApiProvider(base?: string, requireLive = false): ApiProvider {
  let pendingWrite: { body: string; key: string } | undefined;
  let pendingImport: { file: File; revision: number; key: string } | undefined;
  return {
    async load() {
      const w = await snapshot(endpoints.workspace, undefined, base);
      if (requireLive && w.foundation?.dataset !== "live")
        throw new Error("Canlı çalışma alanı bağlantısını kontrol edin.");
      return w;
    },
    async signIn(username, password) {
      await request(
        endpoints.login,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, password }),
        },
        base,
      );
      pendingWrite = undefined;
      pendingImport = undefined;
    },
    async signOut() {
      await request(endpoints.logout, { method: "POST" }, base);
      pendingWrite = undefined;
      pendingImport = undefined;
    },
    async importFile(file, revision) {
      const format = file.name.split(".").at(-1)?.toLowerCase();
      if (format !== "csv" && format !== "xlsx") throw new Error("CSV veya XLSX dosyası seçin.");
      if (pendingImport?.file !== file || pendingImport.revision !== revision)
        pendingImport = { file, revision, key: crypto.randomUUID() };
      const next = await snapshot(
        endpoints.importFile + "?" + new URLSearchParams({ format, expectedRevision: String(revision) }),
        {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream", "Idempotency-Key": pendingImport.key },
          body: file,
        },
        base,
      );
      pendingImport = undefined;
      return next;
    },
    async execute(command, revision) {
      if (command.type.startsWith("demo-"))
        throw new Error("Bu işlem yalnızca sentetik oturumda kullanılabilir.");
      const body = JSON.stringify({ expectedRevision: revision, command });
      if (pendingWrite?.body !== body) pendingWrite = { body, key: crypto.randomUUID() };
      const next = await snapshot(
        endpoints.commands,
        {
          method: "POST",
          headers: { "Content-Type": "application/json", "Idempotency-Key": pendingWrite.key },
          body,
        },
        base,
      );
      if (next.revision <= revision)
        throw new Error("İşlemin güncel sonucu doğrulanamadı. Çalışma alanını yenileyin.");
      pendingWrite = undefined;
      return next;
    },
  };
}
const invoiceSummary = z.object({
  id: z.string(),
  invoiceNumber: z.string().nullish(),
  supplier: z.string().nullish(),
  date: z.string().nullish(),
  currency: z.string().nullish(),
  total: z.number().nullish(),
});
export type InvoiceSummary = z.infer<typeof invoiceSummary>;
export async function confirmedInvoices(signal: AbortSignal) {
  const result = invoiceSummary.array().safeParse(await read(endpoints.invoices, { signal }));
  if (!result.success) throw new Error("Fatura listesi doğrulanamadı.");
  return result.data;
}

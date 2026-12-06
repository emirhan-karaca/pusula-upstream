import {
  workspaceSchema,
  documentLine,
  type Command,
  type IndustrialProvider,
  type Workspace,
} from "../domain";
import { money, qty, shortDate, time } from "../format";
import { answered, primaryMaterial, supplier } from "../selectors";
import { marketOpportunity, opportunityWorkspace, previousPurchase, purchaseSaving, verifiedPurchase } from "../purchase-opportunity";
import {
  candidates,
  documentSeeds,
  historicalActivity,
  initialConversation,
  materialSeeds,
  proformaRisk,
  purchaseRecords,
  quoteSeeds,
  riskSeeds,
  scenario,
  supplierDirectory,
} from "./scenario";
import { dateAfter, previewDecision, project } from "./projections";

const key = "industrial.synthetic.workspace.v2.1";
function initial(): Workspace {
  const materials = materialSeeds.map(
    ({ id, sku, name, category, unit, incumbentId, line, stock, previousPrice, currentPrice }) => ({
      id,
      sku,
      name,
      category,
      unit,
      incumbentId,
      line,
      stock,
      previousPrice,
      currentPrice,
      forecast: project(stock),
    }),
  );
  return structuredClone({
    schemaVersion: 2,
    revision: 0,
    asOf: scenario.asOf,
    reporting: scenario.reporting,
    updatedAt: scenario.asOf + "T" + scenario.clock + ":00+03:00",
    company: scenario.company,
    materials,
    movements: materialSeeds.flatMap((m) =>
      m.weekly.map((n, i) => ({
        id: m.id + "-W" + i,
        materialId: m.id,
        date: dateAfter(scenario.weeklyFrom, i * 7),
        quantity: -n,
        source: "ERP · haftalık tüketim",
      })),
    ),
    suppliers: supplierDirectory(),
    rfq: {
      ...scenario.rfq,
      candidates: candidates.map((c) => c.id),
      status: "awaiting_approval",
      conversations: [],
    },
    quotes: [],
    decision: previewDecision([], 0, scenario.rfq.deadline, "urgent", []),
    order: null,
    documents: documentSeeds,
    erp: scenario.erp,
    risks: riskSeeds,
    purchases: purchaseRecords,
    savings: scenario.savings,
    activity: historicalActivity,
  });
}
function note(w: Workspace, kind: Workspace["activity"][number]["kind"], text: string, screen: string) {
  w.activity.unshift({
    id: "event-" + w.revision + "-" + w.activity.length,
    time: time(w.updatedAt),
    kind,
    text,
    screen,
  });
}
function decide(w: Workspace, profile = w.decision.profile) {
  w.decision = previewDecision(w.quotes, w.rfq.quantity, w.rfq.deadline, profile, w.decision.requestedInfo);
}
function advance(w: Workspace, finish: boolean, opportunity: boolean) {
  if (w.rfq.status !== "running") throw new Error("Ön görüşme yetkisi gerekli.");
  const pending = w.rfq.conversations
    .filter((c) => c.status === "pending")
    .sort((a, b) => scenario.replyOrder.indexOf(a.supplierId) - scenario.replyOrder.indexOf(b.supplierId));
  for (const c of pending.slice(0, finish ? pending.length : opportunity ? 1 : 3)) {
    w.updatedAt = new Date(Date.parse(w.updatedAt) + scenario.minutesPerReply * 60000).toISOString();
    const plan = candidates.find((s) => s.id === c.supplierId)!;
    const offer = quoteSeeds.find((q) => q.supplierId === plan.id);
    c.status = plan.result;
    c.missing = plan.missing;
    let reply = plan.reply;
    if (offer) {
      const quote = {
        ...offer,
        deliveryDate: dateAfter(w.asOf, offer.lead, offer.leadUnit === "business"),
        net: offer.price * w.rfq.quantity + offer.freight,
      };
      w.quotes.push(quote);
      reply =
        qty(quote.available) +
        " adet stok. " +
        money(quote.price, 2) +
        "/adet, nakliye " +
        money(quote.freight) +
        ". Tam miktar için teslim " +
        shortDate(quote.deliveryDate) +
        ". " +
        quote.payment +
        ".";
    }
    if (c.status !== "noreply")
      c.messages.push({
        sender: "supplier",
        at: time(w.updatedAt),
        text: reply ?? "Şu anda istenen miktarda stok bulunmuyor.",
      });
    if (opportunity && c.supplierId === "B" && offer) {
      c.messages.push(
        { sender: "buyer", at: time(w.updatedAt), text: "Karşılaştırma için zamanında teslimat oranınızı paylaşabilir misiniz?" },
        { sender: "supplier", at: time(w.updatedAt), text: "Bu oranı paylaşamıyoruz. İlettiğimiz fiyat ve teslim koşulları geçerli." },
      );
      c.missing = ["Zamanında teslimat oranı · firma paylaşmadı"];
    }
    if (c.status === "human") {
      c.messages.push({
        sender: "buyer",
        at: time(w.updatedAt),
        text: "Talebinizi satın alma sorumlusuna iletiyorum.",
      });
      note(w, "need", plan.name + " için satın alma sorumlusunun kararı gerekiyor.", "sourcing");
    }
  }
  const count = w.rfq.conversations.filter(answered).length;
  if (w.rfq.conversations.every((c) => c.status !== "pending")) {
    w.rfq.status = "completed";
    decide(w);
    note(
      w,
      "done",
      count + " tedarikçiden yanıt alındı. " + w.decision.ranking.length + " teklif incelemeye hazır.",
      "offers",
    );
  } else note(w, "work", count + " tedarikçinin yanıtı görüşme dosyasına eklendi.", "sourcing");
}
function change(w: Workspace, cmd: Command, opportunity = false) {
  switch (cmd.type) {
    case "demo-start-opportunity": {
      const suggestion = marketOpportunity(w);
      if (!suggestion || w.opportunity) throw new Error("Başlatılabilir alım fırsatı bulunamadı.");
      const id = w.rfq.id + "-FIRSAT";
      const rfq: Workspace["rfq"] = { ...w.rfq, id, candidates: [...suggestion.suppliers], conversations: [], status: "awaiting_approval" };
      const separate: Workspace = { ...w, rfq, quotes: [], order: null,
        decision: previewDecision([], 0, rfq.deadline, "urgent", []) };
      change(separate, { type: "authorize", rfqId: id }, true);
      w.opportunity = { rfq: separate.rfq, quotes: separate.quotes, decision: separate.decision, order: null };
      break;
    }
    case "authorize": {
      if (w.rfq.status !== "awaiting_approval" || w.rfq.id !== cmd.rfqId)
        throw new Error("Talep başlatılamadı.");
      w.rfq.status = "running";
      w.rfq.conversations = w.rfq.candidates.map((id) =>
        initialConversation(id, w.rfq.quantity, shortDate(w.rfq.deadline), time(w.updatedAt)),
      );
      note(
        w,
        "work",
        (opportunity ? "Alım fırsatı · " : "") + w.rfq.conversations.length + " tedarikçi için bilgi toplama yetkisi verildi.",
        "sourcing",
      );
      break;
    }
    case "demo-step":
    case "demo-finish":
      advance(w, cmd.type === "demo-finish", opportunity);
      break;
    case "handoff": {
      const c = w.rfq.conversations.find((c) => c.supplierId === cmd.supplierId);
      if (c?.status !== "human" || c.handoff) throw new Error("Bu görüşme için açık devir isteği yok.");
      c.handoff = cmd.choice;
      note(
        w,
        "done",
        supplier(w, c.supplierId) +
          (cmd.choice === "taken" ? " görüşmesi size devredildi." : " görüşmesi kapatıldı."),
        "sourcing",
      );
      break;
    }
    case "priority":
      decide(w, cmd.profile);
      break;
    case "request-info":
      if (
        opportunity ||
        !w.decision.ranking.some((r) => r.quoteId === cmd.quoteId && r.upper > r.lower) ||
        w.decision.requestedInfo.includes(cmd.quoteId)
      )
        throw new Error("Eksik bilgi talebi açılamadı.");
      w.decision.requestedInfo.push(cmd.quoteId);
      note(w, "work", "Eksik performans bilgileri için takip talebi açıldı.", "offers");
      break;
    case "draft": {
      const q = w.quotes.find((q) => q.id === cmd.quoteId);
      if (
        !q ||
        !w.decision.ranking.some((r) => r.quoteId === q.id) ||
        (w.order && w.order.status !== "draft")
      )
        throw new Error("Teklif sipariş taslağına uygun değil.");
      const subtotal = w.rfq.quantity * q.price;
      const tax = Math.round(((subtotal + q.freight) * scenario.vatRate) / 100);
      w.order = {
        id: opportunity ? scenario.orderId + "-FIRSAT" : scenario.orderId,
        quoteId: q.id,
        supplierId: q.supplierId,
        materialId: q.materialId,
        quantity: w.rfq.quantity,
        unitPrice: q.price,
        freight: q.freight,
        subtotal,
        vatRate: scenario.vatRate,
        tax,
        total: subtotal + q.freight + tax,
        currency: q.currency,
        deliveryDate: q.deliveryDate,
        payment: q.payment,
        reference: q.reference,
        status: "draft",
      };
      note(w, "done", supplier(w, q.supplierId) + " teklifi için sipariş taslağı hazırlandı.", "offers");
      break;
    }
    case "order": {
      const o = w.order;
      if (!o || o.status !== "draft" || o.id !== cmd.draftId || o.quoteId !== cmd.quoteId)
        throw new Error("Onaylanabilir taslak bulunamadı.");
      o.status = "ordered";
      const m = primaryMaterial(w);
      m.stock.incoming.push({ date: o.deliveryDate, quantity: o.quantity, source: o.id });
      m.forecast = project(m.stock);
      note(w, "done", supplier(w, o.supplierId) + " siparişi onaylandı. Teslimat bekleniyor.", "offers");
      break;
    }
    case "demo-record-purchase": {
      const order = w.order;
      const baseline = previousPurchase(w);
      if (!order || order.id !== cmd.orderId || order.status === "draft" || !baseline || verifiedPurchase(w))
        throw new Error("Bu sipariş için açık alım kaydı bulunamadı.");
      if (!Number.isSafeInteger(cmd.quantity) || cmd.quantity < 1 || cmd.quantity > order.quantity ||
          !Number.isSafeInteger(cmd.unitPrice) || cmd.unitPrice < 1 ||
          !Number.isSafeInteger(cmd.freight) || cmd.freight < 0 ||
          !["invoice", "voice"].includes(cmd.capture) ||
          !Number.isSafeInteger(cmd.quantity * cmd.unitPrice + cmd.freight))
        throw new Error("Miktarı ve KDV hariç tutarları kontrol edin.");
      const id = order.id + "-ALIM";
      const source = cmd.capture === "invoice" ? "Örnek fatura" : "Örnek ses kaydı";
      const purchase = {
        id,
        date: order.deliveryDate,
        supplierId: order.supplierId,
        materialId: order.materialId,
        quantity: cmd.quantity,
        price: cmd.unitPrice,
        total: cmd.quantity * cmd.unitPrice + cmd.freight,
        source,
        comparison: {
          orderId: order.id,
          baselineId: baseline.id,
          baselineUnitPrice: baseline.price,
          freight: cmd.freight,
          capture: cmd.capture,
        },
      };
      const material = primaryMaterial(w);
      w.purchases.unshift(purchase);
      w.documents.unshift({
        id, reference: id, kind: source, source: supplier(w, order.supplierId), date: purchase.date, status: "approved",
        note: "Onaylı alım kaydı · " + order.id,
        transcript: cmd.capture === "voice"
          ? qty(order.quantity) + " adet " + material.sku + " için " + money(order.unitPrice, 2) + "/adet, nakliye " + money(order.freight, 2) + "."
          : null,
        fields: [["Nakliye (KDV hariç)", money(cmd.freight, 2)], ["Toplam (KDV hariç)", money(purchase.total, 2)]],
        lines: [{ raw: material.sku, name: material.name, unit: material.unit, quantity: cmd.quantity,
          unitPrice: cmd.unitPrice, expectedPrice: baseline.price }],
      });
      const difference = purchaseSaving(purchase);
      note(w, "done", material.sku + " alımı onaylandı. " + (difference > 0
        ? money(difference, 2) + " tasarruf kaydedildi." : "Önceki alımla maliyet karşılaştırıldı."), "documents");
      break;
    }
    case "review-document":
    case "approve-document": {
      const d = w.documents.find((d) => d.id === cmd.documentId);
      if (!d || d.status === "approved") throw new Error("Açık belge bulunamadı.");
      if (cmd.type === "review-document") {
        d.status = "review";
        note(w, "work", d.reference + " örnek belgesi incelemeye açıldı.", "documents");
      } else {
        if (
          d.status !== "review" ||
          !cmd.checked ||
          !documentLine.array().safeParse(cmd.lines).success ||
          cmd.lines.length !== d.lines.length
        )
          throw new Error("Belge alanlarını kontrol edin.");
        d.lines = cmd.lines;
        d.status = "approved";
        if (d.id === proformaRisk.documentId) {
          const risk = w.risks.find((r) => r.id === proformaRisk.riskId);
          const difference = d.lines.reduce(
            (sum, l) =>
              sum + (l.expectedPrice === null ? 0 : Math.round((l.unitPrice - l.expectedPrice) * l.quantity)),
            0,
          );
          if (risk) {
            risk.body =
              d.reference + " onaylı satırlarla sipariş arasındaki fark " + money(difference, 2) + ".";
            risk.resolution = difference === 0 ? "Tutarlar eşleşti" : null;
          }
        }
        note(w, "done", d.reference + " kullanıcı onayıyla kaydedildi.", "documents");
      }
      break;
    }
    case "resolve-risk": {
      const r = w.risks.find((r) => r.id === cmd.riskId);
      if (!r || r.resolution || !r.actions.includes(cmd.choice)) throw new Error("Uyarı güncellenemedi.");
      r.resolution = cmd.choice;
      note(w, "done", r.kind + " · " + cmd.choice, "risk");
      break;
    }
    case "sync":
    case "demo-import":
      w.erp.lastSync = w.updatedAt;
      note(
        w,
        "done",
        cmd.type === "sync"
          ? "Sentetik ERP özeti yenilendi."
          : "Örnek dosya mevcut dış kayıt kimlikleriyle eşleştirildi. Yeni kayıt yok.",
        "erp",
      );
      break;
  }
}
export function createMockProvider(): IndustrialProvider {
  let current: Workspace;
  return {
    async load() {
      try {
        const saved = workspaceSchema.safeParse(JSON.parse(sessionStorage.getItem(key) ?? "null"));
        current = saved.success ? saved.data : initial();
      } catch {
        current = initial();
      }
      return current;
    },
    async execute(cmd, revision, flow) {
      if (!current || current.revision !== revision) throw new Error("Ekrandaki kayıt güncelliğini yitirdi.");
      const next = cmd.type === "demo-reset" ? initial() : structuredClone(current);
      next.revision = revision + 1;
      if (cmd.type !== "demo-reset") {
        if (cmd.type !== "demo-step" && cmd.type !== "demo-finish")
          next.updatedAt = new Date(Date.parse(next.updatedAt) + 60000).toISOString();
        if (flow === "opportunity") {
          const scoped = opportunityWorkspace(next);
          if (!scoped) throw new Error("Alım fırsatı bulunamadı.");
          change(scoped, cmd, true);
          next.opportunity = { rfq: scoped.rfq, decision: scoped.decision, quotes: scoped.quotes, order: scoped.order };
          next.updatedAt = scoped.updatedAt;
        } else change(next, cmd);
      }
      try {
        sessionStorage.setItem(key, JSON.stringify(next));
      } catch {
        /* In-memory demo still works if storage is unavailable. */
      }
      current = next;
      return next;
    },
  };
}

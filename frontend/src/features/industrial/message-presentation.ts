export type PresentedFact = {
  key: string;
  label: string;
  value: string;
};

export type MessagePresentation = {
  text: string;
  facts: PresentedFact[];
};

const labels: Record<string, string> = {
  material: "Malzeme",
  quantity: "Talep miktarı",
  deadline: "Son teslim tarihi",
  code: "Ürün kodu",
  technical: "Teknik uygunluk",
  stock: "Mevcut stok",
  offered: "Teklif edilen miktar",
  unitPrice: "Birim fiyat",
  currency: "Para birimi",
  discountPct: "İskonto",
  vatPct: "KDV",
  freight: "Nakliye",
  minimum: "Minimum sipariş",
  pack: "Paket miktarı",
  delivery: "Teslim tarihi",
  partial: "Kısmi teslimat",
  paymentDays: "Ödeme vadesi",
  depositPct: "Peşinat",
  warranty: "Garanti",
  returns: "İade süresi",
  validUntil: "Teklif geçerliliği",
  declaredNet: "Bildirilen ara toplam",
  declaredTotal: "Bildirilen toplam",
};

const order = [
  "code", "technical", "stock", "offered", "unitPrice", "discountPct", "vatPct", "freight",
  "minimum", "pack", "delivery", "partial", "paymentDays", "depositPct", "warranty", "returns",
  "validUntil", "material", "quantity", "deadline", "declaredNet", "declaredTotal",
];

const enumValues: Record<string, string> = {
  conforming: "Uygun",
  different: "Farklı ürün",
  unconfirmed: "Teyit bekleniyor",
  not_needed: "Gerekli değil",
  unavailable: "Mümkün değil",
  "two lots": "İki sevkiyat",
};

const currencyName = (value: unknown) => String(value ?? "") === "TRY" ? "TL" : String(value ?? "");

function number(value: unknown) {
  const parsed = Number(value);
  return Number.isFinite(parsed)
    ? new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 2 }).format(parsed)
    : String(value ?? "—");
}

function date(value: unknown) {
  const raw = String(value ?? "");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  const parsed = new Date(raw + "T12:00:00Z");
  if (Number.isNaN(parsed.valueOf())) return raw;
  return parsed.toLocaleDateString("tr-TR", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

function duration(value: unknown) {
  return String(value ?? "")
    .replace(/\bmonths?\b/gi, "ay")
    .replace(/\bdays?\b/gi, "gün");
}

function format(key: string, value: unknown, payload: Record<string, unknown>) {
  if (value === null || value === undefined || value === "") return "—";
  if (["delivery", "validUntil", "deadline"].includes(key)) return date(value);
  if (["stock", "offered", "minimum", "pack", "quantity"].includes(key)) return number(value) + " adet";
  if (["discountPct", "vatPct", "depositPct"].includes(key)) return "%" + number(value);
  if (key === "paymentDays") return number(value) + " gün";
  if (key === "unitPrice") return number(value) + " " + currencyName(payload.currency) + "/adet";
  if (["freight", "declaredNet", "declaredTotal"].includes(key)) return number(value) + " " + currencyName(payload.currency || "TRY");
  if (["warranty", "returns"].includes(key)) return duration(value);
  return enumValues[String(value)] ?? String(value);
}

function payloadFrom(body: string) {
  const start = body.indexOf("{");
  const end = body.lastIndexOf("}");
  if (start < 0 || end <= start) return { clean: body.trim(), payload: null as Record<string, unknown> | null };
  let payload: Record<string, unknown> | null = null;
  try {
    const parsed: unknown = JSON.parse(body.slice(start, end + 1));
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) payload = parsed as Record<string, unknown>;
  } catch {}
  return { clean: (body.slice(0, start) + body.slice(end + 1)).trim(), payload };
}

function cleanPrefix(value: string) {
  return value
    .replace(/^(?:Sentetik teklifimiz|İstenen alan için yanıtımız)\.?\s*/i, "")
    .replace(/\s+/g, " ")
    .trim();
}

export function presentMessage(body: string): MessagePresentation {
  const extracted = payloadFrom(body);
  const clean = cleanPrefix(extracted.clean);
  const payload = extracted.payload;
  if (!payload) return { text: clean || "Mesaj içeriği bulunmuyor.", facts: [] };

  const facts = order
    .filter((key) => key !== "currency" && Object.hasOwn(payload, key))
    .map((key) => ({ key, label: labels[key] ?? key, value: format(key, payload[key], payload) }));

  const summary: string[] = [];
  if (payload.offered ?? payload.stock) summary.push(format("offered", payload.offered ?? payload.stock, payload) + " hazır");
  if (payload.unitPrice) summary.push(format("unitPrice", payload.unitPrice, payload));
  if (payload.delivery) summary.push("teslim " + format("delivery", payload.delivery, payload));
  if (payload.paymentDays) summary.push(format("paymentDays", payload.paymentDays, payload) + " vade");

  if (clean) return { text: clean, facts };
  if (summary.length) return { text: "Tedarikçi " + summary.join(" · ") + " olarak bildirdi.", facts };
  if (payload.quantity || payload.material) {
    const request = [payload.material && String(payload.material), payload.quantity && format("quantity", payload.quantity, payload)]
      .filter(Boolean)
      .join(" · ");
    return { text: "Teklif talebi gönderildi" + (request ? ": " + request : "."), facts };
  }
  return { text: "Teklif bilgileri iletildi.", facts };
}

export function messageSummary(body: string) {
  return presentMessage(body).text;
}

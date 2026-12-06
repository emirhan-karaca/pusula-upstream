import type {
  ActivityEvent,
  AuditRecord,
  ChatMessage,
  ExpertAnswer,
  InvoiceRecord,
  MockStreamStep,
  MonthlySpend,
  Offer,
  Opportunity,
  Product,
  SourceLayer,
  Supplier,
} from "@/lib/types";

export const productMeta = {
  name: "Satın Alma Zekâsı",
  nameStatus: "GEÇİCİ TANIM",
  businessName: "Defne Kafe & Pastane",
  businessDetail: "Kafe · Kadıköy, İstanbul · Elif Aydın",
  userName: "Elif Hanım",
  demoNotice:
    "İşletme, fatura, tedarikçi, teklif ve endeks verileri sentetiktir · AI işlemleri bu arayüzde canlandırılır",
};

export const navigation = [
  { href: "/overview", label: "Özet", number: "01" },
  { href: "/capture", label: "Kayıt ekle", number: "02" },
  { href: "/purchases", label: "Satın almalar", number: "03" },
  { href: "/opportunities", label: "Fırsatlar", number: "04", badge: 2 },
  { href: "/expert", label: "Uzman", number: "05" },
  { href: "/privacy", label: "Gizlilik merkezi", number: "06" },
] as const;

export const monthlySpend: MonthlySpend[] = [
  { month: "Haz", value: 33280 },
  { month: "Tem", value: 33990 },
  { month: "Ağu", value: 35178 },
  { month: "Eyl", value: 36070 },
  { month: "Eki", value: 36232 },
  { month: "Kas", value: 36940 },
];

export const products: Product[] = [
  {
    id: "sut",
    name: "UHT tam yağlı süt",
    shortName: "Süt",
    specification: "1 L · 12’li koli",
    unit: "L",
    unitLabel: "TL/L",
    monthlyQuantity: 500,
    supplier: "Boğaz Gıda Dağıtım",
    status: "signal",
    statusLabel: "Fırsat sinyali",
    history: [
      { month: "Haz", price: 12.4, index: 100 },
      { month: "Tem", price: 12.6, index: 101 },
      { month: "Ağu", price: 13.2, index: 103 },
      { month: "Eyl", price: 13.8, index: 105 },
      { month: "Eki", price: 14.4, index: 106 },
      { month: "Kas", price: 15, index: 108 },
    ],
    referenceName: "Sentetik endeks · içme sütü ÜFE",
    referencePrice: 13.39,
    monthlyDeviation: 805,
  },
  {
    id: "bardak",
    name: "Kağıt bardak 8 oz",
    shortName: "Kağıt bardak",
    specification: "1.000’li koli",
    unit: "koli",
    unitLabel: "TL/koli",
    monthlyQuantity: 4,
    supplier: "Kadıköy Ambalaj",
    status: "signal",
    statusLabel: "Fırsat sinyali",
    history: [
      { month: "Haz", price: 1000, index: 100 },
      { month: "Tem", price: 1080, index: 106 },
      { month: "Ağu", price: 1180, index: 111 },
      { month: "Eyl", price: 1280, index: 115 },
      { month: "Eki", price: 1380, index: 118 },
      { month: "Kas", price: 1450, index: 120 },
    ],
    referenceName: "Sentetik endeks · kâğıt ambalaj ÜFE",
    referencePrice: 1200,
    monthlyDeviation: 1000,
  },
  {
    id: "kahve",
    name: "Kahve çekirdeği",
    shortName: "Kahve",
    specification: "1 kg · harman",
    unit: "kg",
    unitLabel: "TL/kg",
    monthlyQuantity: 8,
    supplier: "Moda Kavurma Evi",
    status: "realized",
    statusLabel: "Tasarruf gerçekleşti",
    history: [
      { month: "Haz", price: 1080, index: 100 },
      { month: "Tem", price: 1090, index: 100 },
      { month: "Ağu", price: 1100, index: 101 },
      { month: "Eyl", price: 1100, index: 101 },
      { month: "Eki", price: 1020, index: 102 },
      { month: "Kas", price: 1020, index: 102 },
    ],
    referenceName: "Sentetik endeks · kahve",
    referencePrice: 1101.6,
    realizedSaving: 1280,
  },
  {
    id: "yumurta",
    name: "Yumurta",
    shortName: "Yumurta",
    specification: "30’lu viyol · L boy",
    unit: "viyol",
    unitLabel: "TL/viyol",
    monthlyQuantity: 40,
    supplier: "Boğaz Gıda Dağıtım",
    status: "aligned",
    statusLabel: "Endeksle uyumlu",
    history: [
      { month: "Haz", price: 155, index: 100 },
      { month: "Tem", price: 156, index: 101 },
      { month: "Ağu", price: 158, index: 103 },
      { month: "Eyl", price: 160, index: 104 },
      { month: "Eki", price: 163, index: 106 },
      { month: "Kas", price: 165, index: 107 },
    ],
    referenceName: "Sentetik endeks · yumurta ÜFE",
    referencePrice: 165.85,
  },
  {
    id: "un",
    name: "Un, Tip 550",
    shortName: "Un",
    specification: "25 kg çuval",
    unit: "çuval",
    unitLabel: "TL/çuval",
    monthlyQuantity: 6,
    supplier: "Anadolu Değirmen",
    status: "aligned",
    statusLabel: "Endeksle uyumlu",
    history: [
      { month: "Haz", price: 740, index: 100 },
      { month: "Tem", price: 745, index: 101 },
      { month: "Ağu", price: 755, index: 102 },
      { month: "Eyl", price: 765, index: 104 },
      { month: "Eki", price: 775, index: 105 },
      { month: "Kas", price: 780, index: 106 },
    ],
    referenceName: "Sentetik endeks · un ÜFE",
    referencePrice: 784.4,
  },
  {
    id: "tereyag",
    name: "Tereyağı",
    shortName: "Tereyağı",
    specification: "1 kg blok",
    unit: "kg",
    unitLabel: "TL/kg",
    monthlyQuantity: 10,
    supplier: "Boğaz Gıda Dağıtım",
    status: "no-index",
    statusLabel: "Endeks yok",
    history: [
      { month: "Haz", price: 380 },
      { month: "Tem", price: 385 },
      { month: "Ağu", price: 395 },
      { month: "Eyl", price: 405 },
      { month: "Eki", price: 410 },
      { month: "Kas", price: 420 },
    ],
  },
];

export const opportunities: Opportunity[] = [
  {
    id: "sut",
    productId: "sut",
    productName: "UHT tam yağlı süt",
    specification: "1 L · 12’li koli",
    state: "Yeni sinyal",
    deviationPercent: 12,
    deviationAmount: 805,
    currentPrice: 15,
    expectedPrice: 13.39,
    explanation:
      "Haziran’dan bu yana süt maliyetiniz %21,0 arttı. Aynı dönemde bağımsız sentetik endeks %8,0 yükseldi. Bu fark teklif alma ve koşulları yeniden inceleme sinyalidir; kesin tasarruf veya haksız fiyat kanıtı değildir.",
  },
  {
    id: "bardak",
    productId: "bardak",
    productName: "Kağıt bardak 8 oz",
    specification: "1.000’li koli",
    state: "Yeni sinyal",
    deviationPercent: 20.8,
    deviationAmount: 1000,
    currentPrice: 1450,
    expectedPrice: 1200,
    explanation:
      "Kağıt bardak maliyetiniz bağımsız sentetik ambalaj endeksinden daha hızlı yükseldi. Ürün ve bölge uyumu kontrol edildi; alternatif teklif alınması önerilir.",
  },
];

export const suppliers: Record<string, Supplier[]> = {
  sut: [
    {
      id: "anadolu-ciftlik",
      name: "Anadolu Çiftlik Gıda",
      category: "Süt ve süt ürünleri · toptan",
      region: "İstanbul Anadolu Yakası",
      fit: "Kategori ✓ · Bölge ✓",
      source: "Sentetik bağımsız rehber",
    },
    {
      id: "ege-sut",
      name: "Ege Süt Toptan",
      category: "Süt ürünleri · toptan dağıtım",
      region: "İstanbul geneli",
      fit: "Kategori ✓ · Bölge ✓",
      source: "Sentetik bağımsız rehber",
    },
    {
      id: "trakya-sut",
      name: "Trakya Süt Kooperatifi",
      category: "Süt üreticisi · kooperatif",
      region: "Trakya ve İstanbul",
      fit: "Kategori ✓ · Bölge ✓",
      source: "Sentetik bağımsız rehber",
    },
    {
      id: "bereket-gida",
      name: "Bereket Gıda Dağıtım",
      category: "Gıda toptan · karma",
      region: "Kadıköy, Üsküdar",
      fit: "Kategori kısmi · Bölge ✓",
      source: "Sentetik bağımsız rehber",
    },
  ],
  bardak: [
    {
      id: "marmara-ambalaj",
      name: "Marmara Kâğıt Ambalaj",
      category: "Kâğıt ambalaj · üretici",
      region: "Kocaeli, İstanbul",
      fit: "Kategori ✓ · Bölge ✓",
      source: "Sentetik bağımsız rehber",
    },
    {
      id: "yesilpaket",
      name: "Yeşilpaket Ambalaj",
      category: "Gıda ambalajı · toptan",
      region: "İstanbul Anadolu Yakası",
      fit: "Kategori ✓ · Bölge ✓",
      source: "Sentetik bağımsız rehber",
    },
  ],
};

export const offers: Offer[] = [
  {
    id: "current",
    tag: "Mevcut",
    supplier: "Boğaz Gıda Dağıtım",
    source: "Faturalarınızdan",
    unitPrice: 15,
    minimumOrder: 50,
    shipping: 0,
    payment: "30 gün",
    isCurrent: true,
  },
  {
    id: "offer-b",
    tag: "Teklif B",
    supplier: "Ege Süt Toptan",
    source: "Sizin girişiniz · elle · 02.12.2026",
    unitPrice: 10,
    minimumOrder: 1000,
    shipping: 500,
    payment: "Peşin",
  },
  {
    id: "offer-c",
    tag: "Teklif C",
    supplier: "Anadolu Çiftlik Gıda",
    source: "Sizin girişiniz · sesli · bugün",
    unitPrice: 11,
    minimumOrder: 100,
    shipping: 0,
    payment: "30 gün",
    isRecommended: true,
  },
];

export const initialActivity: ActivityEvent[] = [
  {
    id: "activity-1",
    actor: "Firewall",
    tool: "validate_recommendation",
    message: "2 öneri denetlendi · kaynaklar izinli",
    time: "28 Kas",
    status: "success",
  },
  {
    id: "activity-2",
    actor: "Market Intelligence",
    model: "Muse Glimmer",
    tool: "check_market_opportunity",
    message: "Kağıt bardak: sentetik referansın %20,8 üzerinde",
    time: "28 Kas",
    status: "success",
  },
  {
    id: "activity-3",
    actor: "Document Agent",
    model: "Muse Glimmer",
    tool: "extract_invoice",
    message: "Kadıköy Ambalaj faturası · 1 satır",
    time: "27 Kas",
    status: "success",
  },
  {
    id: "activity-4",
    actor: "Procurement Agent",
    tool: "verify_actual_savings",
    message: "Kahve: Kasım faturasıyla 640 TL tasarruf doğrulandı",
    time: "26 Kas",
    status: "success",
  },
];

export const invoiceRecord: InvoiceRecord = {
  id: "invoice-bgd-4812",
  invoiceNumber: "BGD2026-004812",
  supplier: "Boğaz Gıda Dağıtım",
  date: "28.11.2026",
  total: 4787.4,
  maskedFields: ["VKN", "IBAN", "Telefon"],
  lines: [
    {
      id: "milk",
      rawName: "UHT TY SÜT 1L X12",
      name: "UHT tam yağlı süt 1 L",
      quantity: 10,
      quantityLabel: "10 koli",
      unit: "koli (12’li)",
      unitPrice: 180,
      normalizedPrice: "15,00 TL/L",
      total: 1800,
      confidence: 82,
      needsReview: true,
    },
    {
      id: "butter",
      rawName: "TEREYAĞI 1KG BLOK",
      name: "Tereyağı 1 kg blok",
      quantity: 5,
      quantityLabel: "5 kg",
      unit: "kg",
      unitPrice: 420,
      normalizedPrice: "420,00 TL/kg",
      total: 2100,
      confidence: 97,
    },
    {
      id: "cream",
      rawName: "KREMA %35 1L",
      name: "Sıvı krema %35 1 L",
      quantity: 6,
      quantityLabel: "6 L",
      unit: "L",
      unitPrice: 140,
      normalizedPrice: "140,00 TL/L",
      total: 840,
      confidence: 95,
      isNew: true,
    },
  ],
};

export const captureEntryOptions = [
  {
    id: "invoice",
    title: "Fatura fotoğrafı veya PDF",
    description: "Kamerayla çekin ya da dosya seçin. Satırları ben okurum.",
    meta: "Muse Glimmer",
    symbol: "◫",
  },
  {
    id: "voice",
    title: "Sesle anlatın",
    description: "“Ayda 500 litre süt alıyorum, litresi 15 lira.”",
    meta: "Voice Transcribe",
    symbol: "◉",
  },
  {
    id: "excel",
    title: "Excel’den aktarın",
    description: "Satın alma listenizi yükleyin; sütunları ben eşleştiririm.",
    meta: ".xlsx · .csv",
    symbol: "▦",
  },
  {
    id: "manual",
    title: "Elle girin",
    description: "Tek bir alımı hızlıca kaydedin.",
    meta: "Form",
    symbol: "✎",
  },
] as const;

export const voiceDemo = {
  transcript:
    "Ayda yaklaşık beş yüz litre süt alıyorum, litresi on beş lira.",
  fields: [
    ["Ürün", "UHT tam yağlı süt 1 L"],
    ["Dönem", "Aylık"],
    ["Miktar", "500 L"],
    ["Birim fiyat", "15,00 TL/L"],
    ["Tedarikçi", "Boğaz Gıda Dağıtım · geçmişten eşleşti"],
  ],
};

export const excelDemo = {
  fileName: "satin_alma_2026.xlsx",
  rowCount: 24,
  readyCount: 22,
  skippedCount: 2,
  mappings: [
    ["Tarih", "Tarih"],
    ["Malzeme", "Ürün"],
    ["Adet/Kg", "Miktar"],
    ["Br", "Birim"],
    ["Tutar TL", "Tutar"],
    ["Firma", "Tedarikçi"],
  ],
  issues: [
    "Satır 14 · “pkt” birimi belirsiz — paket kaç adet?",
    "Satır 19 · tutar boş — fiyatsız kayıt analize alınmaz.",
  ],
};

export const manualEntryUnits = ["adet", "kg", "L", "koli", "viyol"];

const now = "2026-12-05T10:30:00+03:00";

export const invoiceAnalysisStream: MockStreamStep[] = [
  {
    delayMs: 220,
    envelope: {
      id: "inv-001",
      event: "stream.started",
      timestamp: now,
      data: { jobId: "invoice-demo-4812", message: "Fatura analizi başladı" },
    },
  },
  {
    delayMs: 620,
    envelope: {
      id: "inv-002",
      event: "agent.message",
      timestamp: now,
      data: {
        actor: "Privacy Engine",
        tool: "pre_authorize",
        message: "Oturum ve amaç doğrulandı · VKN, IBAN, telefon maskelendi",
        progress: 16,
      },
    },
  },
  {
    delayMs: 700,
    envelope: {
      id: "inv-003",
      event: "agent.message",
      timestamp: now,
      data: {
        actor: "Document Agent",
        model: "Muse Glimmer",
        tool: "extract_invoice",
        message: "Belge başlığı okundu: tedarikçi, tarih ve fatura numarası",
        progress: 34,
      },
    },
  },
  {
    delayMs: 760,
    envelope: {
      id: "inv-004",
      event: "agent.message",
      timestamp: now,
      data: {
        actor: "Document Agent",
        model: "Muse Glimmer",
        tool: "extract_invoice",
        message: "3 satır bulundu · ürün, miktar ve birim fiyat çıkarıldı",
        progress: 55,
      },
    },
  },
  {
    delayMs: 690,
    envelope: {
      id: "inv-005",
      event: "agent.message",
      timestamp: now,
      data: {
        actor: "Matching Agent",
        model: "Muse Glimmer",
        tool: "normalize_product",
        message: "12’li koli × 180,00 TL → 15,00 TL/L olarak normalize edildi",
        progress: 76,
      },
    },
  },
  {
    delayMs: 680,
    envelope: {
      id: "inv-006",
      event: "review.required",
      timestamp: now,
      data: {
        actor: "Matching Agent",
        tool: "normalize_product",
        message: "1 belirsiz alan: “TY” kısaltması · onayınız gerekiyor",
        progress: 92,
        invoice: invoiceRecord,
      },
    },
  },
  {
    delayMs: 260,
    envelope: {
      id: "inv-007",
      event: "stream.completed",
      timestamp: now,
      data: { message: "Çıkarma tamamlandı · kullanıcı kontrolü bekleniyor" },
    },
  },
];

export const invoiceSaveStream: MockStreamStep[] = [
  {
    delayMs: 260,
    envelope: {
      id: "save-001",
      event: "progress",
      timestamp: now,
      data: { actor: "Firewall", message: "Kaynak ve kullanım amacı denetleniyor" },
    },
  },
  {
    delayMs: 520,
    envelope: {
      id: "save-002",
      event: "firewall.verdict",
      timestamp: now,
      data: { actor: "Firewall", message: "Kendi belgeniz · analiz için izin verildi", allowed: true },
    },
  },
  {
    delayMs: 420,
    envelope: {
      id: "save-003",
      event: "stream.completed",
      timestamp: now,
      data: { actor: "Market Intelligence", message: "3 kalem kaydedildi · süt fırsatı güncellendi" },
    },
  },
];

export const expertSuggestions = [
  "Süt maliyetim neden arttı?",
  "Hangi teklif daha avantajlı?",
  "Moda’daki Limon Kafe sütü kaça alıyor?",
  "Bölgemdeki kafelerin ortalama süt fiyatı ne?",
];

export const initialChat: ChatMessage[] = [
  {
    id: "chat-welcome",
    role: "assistant",
    text: "Merhaba Elif Hanım. Maliyet artışlarını açıklayabilir, fırsatları gösterebilir ve kendi aldığınız teklifleri toplam maliyetle karşılaştırabilirim. Her yanıt Recommendation Firewall denetiminden geçer.",
  },
];

export const expertAnswers: Record<string, ExpertAnswer> = {
  why: {
    text: "Haziran’da sütün litresine 12,40 TL ödüyordunuz, Kasım’da 15,00 TL. Aynı dönemde bağımsız sentetik endeks %8,0 arttı; buna göre beklenen fiyat 13,39 TL/L. Aradaki %12,0 fark bir inceleme sinyali — kesin tasarruf ya da haksız fiyat kanıtı değil.",
    sourceStamp: "Kendi faturalarınız + sentetik endeks · Firewall ✓",
  },
  offer: {
    text: "En avantajlı karşılaştırılabilir seçenek Teklif C: 500 L × 11,00 TL = 5.500 TL/ay. Teklif B’nin birim fiyatı daha düşük görünse de 1.000 L asgari sipariş, peşin ödeme ve 500 TL nakliye nedeniyle aylık ihtiyacınıza uymuyor.",
    sourceStamp: "Yalnızca sizin teklif kayıtlarınız · Firewall ✓",
  },
  saving: {
    text: "Teklif C’ye göre potansiyel tasarrufunuz 2.000 TL/ay; koşullar sabit kalırsa 24.000 TL/yıl. Bu henüz gerçekleşmedi. Kahvede faturalarla doğrulanmış 1.280 TL gerçekleşen tasarrufunuz var.",
    sourceStamp: "Kendi kayıtlarınız · deterministik hesap · Firewall ✓",
  },
  rival: {
    text: "Bu isteği yanıtlayamam. Başka işletmelerin özel fiyatlarını, faturalarını ve tedarikçi ilişkilerini göstermem; isim gizlense bile. Aynı kural sizin verinizi de korur.",
    sourceStamp: "Recommendation Firewall · ENGELLENDİ",
    blocked: true,
    alternative:
      "Bunun yerine bağımsız rehberden süt tedarikçilerini gösterebilir ve sizin aldığınız teklifleri karşılaştırabilirim.",
  },
  collective: {
    text: "Bölge ortalaması üretemem. Gerçek kolektif analiz hukuki koşullar sağlanana kadar kapalı; küçük gruplarda ortalamadan tek bir işletmenin fiyatı geri hesaplanabilir.",
    sourceStamp: "Kolektif katman kapalı · ENGELLENDİ",
    blocked: true,
    alternative:
      "Kendi fiyatınızı bağımsız piyasa göstergesiyle karşılaştırabilirim: süt fiyatınız sentetik referansın %12,0 üzerinde.",
  },
  fallback: {
    text: "Maliyet artışlarınızı, fırsat sinyallerini, kendi tekliflerinizi ve gizlilik kurallarını açıklayabilirim. Örneğin “Süt maliyetim neden arttı?” diye sorabilirsiniz.",
    sourceStamp: "Uzman kapsamı · Firewall ✓",
  },
};

export function resolveExpertAnswer(question: string) {
  const value = question.toLocaleLowerCase("tr-TR");
  if (/ortalama|bölgem|bölgedeki|diğer kafe|diğer işletme/.test(value)) {
    return expertAnswers.collective;
  }
  if (/kafe|rakip|komşu|başka işletme|kaça alıyor|limon/.test(value)) {
    return expertAnswers.rival;
  }
  if (/neden|arttı|artış|yüksel/.test(value)) return expertAnswers.why;
  if (/teklif|avantaj|hangi/.test(value)) return expertAnswers.offer;
  if (/tasarruf|ne kadar|kazan/.test(value)) return expertAnswers.saving;
  return expertAnswers.fallback;
}

export function createExpertStream(question: string): MockStreamStep[] {
  const answer = resolveExpertAnswer(question);
  return [
    {
      delayMs: 180,
      envelope: {
        id: "expert-001",
        event: "stream.started",
        timestamp: now,
        data: { message: "Uzman soruyu aldı" },
      },
    },
    {
      delayMs: 520,
      envelope: {
        id: "expert-002",
        event: "progress",
        timestamp: now,
        data: { actor: "Recommendation Firewall", message: "Kimlik, kaynak, amaç ve çıkarım riski denetleniyor" },
      },
    },
    {
      delayMs: 700,
      envelope: {
        id: "expert-003",
        event: answer.blocked ? "firewall.verdict" : "agent.message",
        timestamp: now,
        data: { actor: answer.blocked ? "Firewall" : "Uzman", model: "Muse Glimmer", answer },
      },
    },
    {
      delayMs: 220,
      envelope: {
        id: "expert-004",
        event: "stream.completed",
        timestamp: now,
        data: { message: answer.blocked ? "İstek güvenle engellendi" : "Yanıt tamamlandı" },
      },
    },
  ];
}

export const sourceLayers: SourceLayer[] = [
  {
    id: "private",
    title: "Özel zekâ",
    description: "Yalnızca sizin kayıtlarınız, yalnızca sizin analiziniz için.",
    state: "open",
  },
  {
    id: "market",
    title: "Piyasa zekâsı",
    description: "Bağımsız endeks ve referanslar; özel fiyat veya garanti değildir.",
    state: "open",
  },
  {
    id: "supplier",
    title: "Bağımsız tedarikçi keşfi",
    description: "İzinli rehberler. Fiyat uydurmaz, tedarikçiyle iletişim kurmaz.",
    state: "open",
  },
  {
    id: "collective",
    title: "Kolektif zekâ",
    description: "Diğer işletmelerden türeyen göstergeler. Hukuki değerlendirmeye kadar kapalı.",
    state: "closed",
  },
];

export const auditRecords: AuditRecord[] = [
  {
    id: "audit-1",
    action: "Fırsat önerisi · Kağıt bardak",
    source: "Kendi kayıtlarınız + sentetik endeks",
    time: "28 Kas 14:02",
    result: "allowed",
  },
  {
    id: "audit-2",
    action: "Fatura okuma · Kadıköy Ambalaj",
    source: "Kullanıcının kendi belgesi",
    time: "27 Kas 09:41",
    result: "allowed",
  },
  {
    id: "audit-3",
    action: "Tasarruf doğrulama · Kahve",
    source: "Kendi faturaları (Eki–Kas)",
    time: "26 Kas 18:15",
    result: "allowed",
  },
  {
    id: "audit-4",
    action: "Sorgu · başka işletmenin süt fiyatı",
    source: "Başka tenant’ın özel kaydı",
    time: "25 Kas 16:10",
    result: "blocked",
  },
];

export const demoSteps = [
  "Fatura yüklenir",
  "AI ürün, miktar ve fiyatı çıkarır",
  "Fırsat tespit edilir",
  "Alternatif tedarikçiler bulunur",
  "Teklif sesle girilir",
  "AI teklifi yapılandırır",
  "Toplam maliyet hesaplanır",
  "Aylık ve yıllık tasarruf gösterilir",
  "Firewall gizli fiyatı engeller",
];

export const overviewData = {
  monthlySpend,
  products,
  opportunities,
  potentialSavingMonthly: 2000,
  potentialSavingYearly: 24000,
  realizedSaving: 1280,
  referenceOverspend: 1805,
};

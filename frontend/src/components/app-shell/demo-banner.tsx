import { useDemo } from "@/components/providers/demo-provider";

export function DemoBanner() {
  const { mode } = useDemo();
  const caption = {
    demo: "Sentetik demo sağlayıcısı · Örnek fatura, teklif ve referanslar",
    synthetic: "Hackathon · Onaylı örnekte Muse Glimmer görsel analizi",
    live: "Canlı bağlantı · Belge metni paylaşılmadan önce yerelde maskelenir",
    unavailable: "Backend bağlantısı kurulamadı",
    connecting: "Backend modu kontrol ediliyor",
  }[mode];
  return (
    <div className="flex min-h-9 flex-wrap items-center gap-2.5 border-b border-line bg-paper-deep px-4 py-2 font-mono text-[0.62rem] tracking-[0.04em] text-ink-2 sm:px-5">
      <span className="rounded bg-ink px-1.5 py-0.5 text-paper">
        {mode === "synthetic" ? "SENTETİK" : mode === "demo" ? "DEMO" : "API"}
      </span>
      <span>{caption}</span>
    </div>
  );
}

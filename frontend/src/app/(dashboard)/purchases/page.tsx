import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { Suspense } from "react";

import { ProductHistoryChart } from "@/components/charts/product-history-chart";
import { DashboardSkeleton } from "@/components/shared/dashboard-skeleton";
import { PageIntro } from "@/components/shared/page-intro";
import { SectionLabel } from "@/components/shared/section-label";
import { SourceStamp } from "@/components/shared/source-stamp";
import { StatusPill } from "@/components/shared/status-pill";
import { buttonVariants } from "@/components/ui/button";
import { api } from "@/lib/api";
import { marketDeviation } from "@/lib/domain/pricing";
import {
  calculateMonthlyCost,
  calculateProductChange,
  formatCurrency,
  formatDecimal,
  formatPercent,
} from "@/lib/format";
import { cn } from "@/lib/utils";
import { workspaceRequest } from "@/lib/workspace-server";

type PurchasesProps = { searchParams: Promise<{ product?: string }> };

export default function PurchasesPage(props: PurchasesProps) {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <PurchasesContent {...props} />
    </Suspense>
  );
}

async function PurchasesContent({ searchParams }: PurchasesProps) {
  const params = await searchParams;
  const { mode } = await api.status.get();
  if (mode !== "demo") {
    const invoices = await api.invoice.list(await workspaceRequest());
    return (
      <section className="flex flex-col gap-6">
        <PageIntro eyebrow="SATIN ALMALAR" title="Onaylanmış faturalar" />
        {!invoices.length ? (
          <div className="rounded-2xl border bg-surface p-5">
            <p className="mb-3 text-sm text-ink-2">Bu oturumda onaylanmış fatura bulunmuyor.</p>
            <Link href="/capture?type=invoice" className={buttonVariants()}>Fatura ekle</Link>
          </div>
        ) : invoices.map((invoice) => (
          <article key={invoice.id} className="rounded-2xl border bg-surface p-5">
            <h2 className="font-serif text-xl">{invoice.supplier ?? "Tedarikçi belirtilmedi"}</h2>
            <p className="text-xs text-ink-2">{[invoice.invoiceNumber, invoice.date].filter(Boolean).join(" · ")}</p>
            <ul className="mt-4 space-y-2">
              {invoice.lines.map((line) => (
                <li key={line.id} className="flex items-center justify-between gap-2 border-t pt-2 text-sm">
                  <span>{line.name}</span>
                  <span className="font-mono">{line.quantityLabel} · {line.normalizedPrice}</span>
                </li>
              ))}
            </ul>
          </article>
        ))}
      </section>
    );
  }
  const products = await api.products.list();
  const selected = products.find((product) => product.id === params.product) ?? products[0];
  const first = selected.history[0];
  const current = selected.history.at(-1)!;
  const change = calculateProductChange(selected.history);
  const expectedPrice = selected.referencePrice;
  const deviation = marketDeviation(first, current, selected.monthlyQuantity)?.deviationPercent;

  return (
    <section className="flex flex-col gap-6">
      <PageIntro
        eyebrow="SATIN ALMALAR · HAZİRAN–KASIM 2026"
        title="Ne aldınız, ne ödediniz, nasıl değişti."
      />

      <div className="flex items-start gap-5">
        <aside className="sticky top-5 hidden w-[286px] shrink-0 flex-col gap-1.5 xl:flex">
          {products.map((product) => {
            const active = product.id === selected.id;
            return (
              <Link
                key={product.id}
                href={"/purchases?product=" + product.id}
                className={cn(
                  "flex flex-col gap-1.5 rounded-2xl border px-3.5 py-3 transition-colors",
                  active
                    ? "border-ink bg-surface"
                    : "border-transparent hover:bg-surface",
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-[0.82rem] font-semibold">{product.name}</span>
                  <span className="font-mono text-[0.68rem]">
                    {formatPercent(calculateProductChange(product.history))}
                  </span>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[0.7rem] text-ink-2">
                    {formatDecimal(product.history.at(-1)!.price)} {product.unitLabel}
                  </span>
                  <StatusPill status={product.status} label={product.statusLabel} />
                </div>
              </Link>
            );
          })}
        </aside>

        <div className="min-w-0 flex-1 space-y-4">
          <div className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 xl:hidden">
            {products.map((product) => (
              <Link
                key={product.id}
                href={"/purchases?product=" + product.id}
                className={cn(
                  "shrink-0 rounded-full border border-line px-3.5 py-2 text-[0.76rem]",
                  product.id === selected.id ? "bg-ink text-paper" : "bg-surface text-ink",
                )}
              >
                {product.shortName}
              </Link>
            ))}
          </div>

          <div className="flex flex-col gap-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="font-serif text-[2rem] leading-tight sm:text-[2.35rem]">
                {selected.name}
              </h2>
              <StatusPill status={selected.status} label={selected.statusLabel} />
            </div>
            <p className="text-[0.78rem] text-ink-2">
              {selected.specification} · Tedarikçi: {selected.supplier}
            </p>
          </div>

          <div className="grid overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-2 lg:grid-cols-4 lg:gap-px">
            {[
              ["Güncel birim fiyat", formatDecimal(current.price) + " " + selected.unitLabel],
              ["6 ayda değişim", formatPercent(change)],
              ["Aylık miktar", selected.monthlyQuantity + " " + selected.unit + "/ay"],
              ["Aylık maliyet", formatCurrency(calculateMonthlyCost(selected))],
            ].map(([label, value]) => (
              <div key={label} className="bg-surface p-3.5">
                <div className="text-[0.67rem] text-ink-3">{label}</div>
                <div className="mt-1 font-serif text-[1.5rem] leading-tight">{value}</div>
              </div>
            ))}
          </div>

          <div className="rounded-[1.2rem] border border-line bg-surface p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <SectionLabel>Ödediğiniz birim fiyat</SectionLabel>
              {selected.referenceName ? (
                <div className="flex items-center gap-2 text-[0.68rem] text-ink-2">
                  <span className="w-5 border-t-2 border-dashed border-success" />
                  Bağımsız referans ({selected.referenceName})
                </div>
              ) : null}
            </div>
            <ProductHistoryChart product={selected} />
          </div>

          {selected.status === "signal" && expectedPrice && deviation !== undefined ? (
            <div className="flex flex-col gap-3 rounded-[1.2rem] border border-opportunity/25 bg-opportunity-soft/55 p-5">
              <SectionLabel className="text-opportunity">
                MALİYET SAPMASI · MARKET INTELLIGENCE
              </SectionLabel>
              {[
                ["Haziran fiyatınız", formatDecimal(first.price) + " " + selected.unitLabel],
                ["Bağımsız endeks", first.index + " → " + current.index],
                ["Beklenen fiyat", formatDecimal(expectedPrice) + " " + selected.unitLabel],
                ["Kasım fiyatınız", formatDecimal(current.price) + " " + selected.unitLabel],
                ["Sapma", formatPercent(deviation)],
              ].map(([label, value], index) => (
                <div
                  key={label}
                  className="flex items-center justify-between gap-3 border-b border-opportunity/15 pb-2 text-[0.78rem]"
                >
                  <span className="text-ink-2">{label}</span>
                  <span className={cn("font-mono", index === 4 && "font-semibold text-opportunity") }>
                    {value}
                  </span>
                </div>
              ))}
              <p className="text-[0.72rem] leading-5 text-ink-2">
                Referansın üzerindeki harcama yaklaşık {formatCurrency(selected.monthlyDeviation ?? 0)}/ay.
                Bu bir inceleme ve teklif alma sinyalidir; kesin tasarruf değildir.
              </p>
              <div className="flex flex-wrap gap-2">
                <Link
                  href={"/opportunities/" + selected.id}
                  className={cn(
                    buttonVariants(),
                    "h-11 rounded-full bg-ink px-5 text-paper hover:bg-ink/90",
                  )}
                >
                  Fırsatı incele <ChevronRight className="size-3.5" />
                </Link>
                <Link
                  href="/expert"
                  className={cn(buttonVariants({ variant: "outline" }), "h-11 rounded-full")}
                >
                  Uzmana sor
                </Link>
              </div>
            </div>
          ) : null}

          {selected.status === "realized" ? (
            <div className="rounded-[1.2rem] border border-success/25 bg-success-soft/60 p-5">
              <SectionLabel className="text-success">
                GERÇEKLEŞEN TASARRUF · verify_actual_savings
              </SectionLabel>
              <p className="mt-3 font-serif text-[1.45rem] leading-7">
                Ekim’de Galata Kahve Toptan yerine Moda Kavurma Evi.
              </p>
              <p className="mt-2 text-[0.78rem] leading-5 text-ink-2">
                8 kg × 80 TL = 640 TL/ay. Ekim ve Kasım faturalarıyla doğrulandı:
                toplam <strong className="text-ink">1.280 TL</strong> gerçekleşen tasarruf.
              </p>
            </div>
          ) : null}

          {selected.status === "aligned" ? (
            <div className="rounded-[1.2rem] border border-line bg-surface p-5 text-[0.82rem] leading-6">
              Fiyatınız bağımsız endeksle uyumlu. Şu an fırsat sinyali yok; izlemeye devam ediyorum.
            </div>
          ) : null}

          {selected.status === "no-index" ? (
            <div className="rounded-[1.2rem] border-2 border-dashed border-line-strong p-5">
              <SectionLabel>KARŞILAŞTIRMA YAPILMADI</SectionLabel>
              <p className="mt-2 text-[0.82rem] leading-6">
                Bu ürün için uygun bağımsız endeks bulunamadı. Kural gereği tahmin üretmem;
                teklif alırsanız onu karşılaştırabilirim.
              </p>
            </div>
          ) : null}

          <div className="overflow-x-auto rounded-[1.2rem] border border-line bg-surface px-5 pb-2">
            <div className="grid min-w-[620px] grid-cols-[90px_1.5fr_90px_110px_100px] gap-3 border-b border-line py-3 font-mono text-[0.62rem] tracking-[0.06em] text-ink-3">
              <span>DÖNEM</span>
              <span>TEDARİKÇİ</span>
              <span>MİKTAR</span>
              <span>BİRİM FİYAT</span>
              <span className="text-right">TUTAR</span>
            </div>
            {[...selected.history].reverse().map((item, index) => (
              <div
                key={item.month}
                className="grid min-w-[620px] grid-cols-[90px_1.5fr_90px_110px_100px] gap-3 border-b border-line/60 py-3 text-[0.76rem]"
              >
                <span>{item.month} 2026</span>
                <span className="text-ink-2">
                  {selected.id === "kahve" && index > 1 ? "Galata Kahve Toptan" : selected.supplier}
                </span>
                <span>{selected.monthlyQuantity} {selected.unit}</span>
                <span className="font-mono">{formatDecimal(item.price)}</span>
                <span className="text-right font-mono">
                  {formatCurrency(item.price * selected.monthlyQuantity)}
                </span>
              </div>
            ))}
          </div>

          <SourceStamp>
            KAYNAK · Kendi faturalarınız + sentetik bağımsız endeks · FIREWALL ✓
          </SourceStamp>
        </div>
      </div>
    </section>
  );
}

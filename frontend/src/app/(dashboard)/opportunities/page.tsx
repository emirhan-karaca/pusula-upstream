import Link from "next/link";
import { ArrowUpRight, ShieldCheck, TrendingDown } from "lucide-react";
import { Suspense } from "react";

import { DashboardSkeleton } from "@/components/shared/dashboard-skeleton";
import { PageIntro } from "@/components/shared/page-intro";
import { SectionLabel } from "@/components/shared/section-label";
import { SourceStamp } from "@/components/shared/source-stamp";
import { buttonVariants } from "@/components/ui/button";
import { api } from "@/lib/api";
import { formatCurrency, formatDecimal, formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";

export default function OpportunitiesPage() {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <OpportunitiesContent />
    </Suspense>
  );
}

async function OpportunitiesContent() {
  const opportunities = await api.opportunities.list();
  if (opportunities.length === 0) {
    return (
      <PageIntro
        eyebrow="FIRSATLAR"
        title="Henüz doğrulanmış fırsat sinyali yok."
        description="Bir sinyal için kendi fiyat geçmişiniz ve uygun bir bağımsız referans gerekir."
      />
    );
  }
  const totalDeviation = opportunities.reduce(
    (total, opportunity) => total + opportunity.deviationAmount,
    0,
  );

  return (
    <section className="flex flex-col gap-7">
      <PageIntro
        eyebrow="FIRSATLAR · KASIM 2026"
        title={
          <>
            İki kalemde <em className="text-opportunity">incelemeye değer</em> bir
            maliyet farkı var.
          </>
        }
        description="Fırsatlar yalnızca sizin fiyat geçmişinizle bağımsız sentetik referansların sapmasından oluşur. Bir fırsat, garanti edilmiş tasarruf veya tedarikçi hakkında hüküm değildir."
      />

      <div className="grid gap-4 md:grid-cols-2">
        {opportunities.map((opportunity, index) => (
          <article
            key={opportunity.id}
            className="group flex min-h-[370px] flex-col rounded-[1.35rem] border border-line bg-surface p-5.5 transition-transform duration-300 hover:-translate-y-1"
          >
            <div className="flex items-start justify-between gap-4">
              <div>
                <SectionLabel>0{index + 1} · {opportunity.state}</SectionLabel>
                <h2 className="mt-3 font-serif text-[2rem] leading-[1.02]">
                  {opportunity.productName}
                </h2>
                <p className="mt-1.5 text-[0.76rem] text-ink-2">
                  {opportunity.specification}
                </p>
              </div>
              <span className="grid size-11 shrink-0 place-items-center rounded-full bg-opportunity-soft text-opportunity">
                <TrendingDown className="size-5" />
              </span>
            </div>

            <div className="my-5 grid grid-cols-3 overflow-hidden rounded-xl border border-line bg-line gap-px">
              <div className="bg-paper p-3">
                <span className="text-[0.63rem] text-ink-3">Güncel</span>
                <div className="mt-1 font-serif text-xl">
                  {formatDecimal(opportunity.currentPrice)}
                </div>
              </div>
              <div className="bg-paper p-3">
                <span className="text-[0.63rem] text-ink-3">Referans</span>
                <div className="mt-1 font-serif text-xl">
                  {formatDecimal(opportunity.expectedPrice)}
                </div>
              </div>
              <div className="bg-opportunity-soft p-3">
                <span className="text-[0.63rem] text-opportunity">Sapma</span>
                <div className="mt-1 font-serif text-xl text-opportunity">
                  {formatPercent(opportunity.deviationPercent)}
                </div>
              </div>
            </div>

            <p className="text-[0.78rem] leading-5.5 text-ink-2">
              {opportunity.explanation}
            </p>

            <div className="mt-auto flex flex-wrap items-end justify-between gap-4 border-t border-line pt-4">
              <div>
                <div className="font-mono text-[0.6rem] tracking-[0.08em] text-ink-3">
                  REFERANS ÜZERİ HARCAMA
                </div>
                <div className="mt-1 font-serif text-[1.45rem]">
                  ≈ {formatCurrency(opportunity.deviationAmount)}/ay
                </div>
              </div>
              <Link
                href={`/opportunities/${opportunity.id}`}
                className={cn(buttonVariants(), "h-10 rounded-full px-4")}
              >
                İncele <ArrowUpRight className="size-3.5" />
              </Link>
            </div>
          </article>
        ))}
      </div>

      <div className="grid gap-4 rounded-[1.25rem] border border-line bg-surface p-5 sm:grid-cols-[1fr_auto] sm:items-center">
        <div className="flex gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-full bg-success-soft text-success">
            <ShieldCheck className="size-4" />
          </span>
          <div>
            <SectionLabel>RECOMMENDATION FIREWALL</SectionLabel>
            <p className="mt-1.5 max-w-2xl text-[0.78rem] leading-5 text-ink-2">
              Hiçbir rakibin özel fiyatı kullanılmadı. Tedarikçi keşfi bağımsız
              kaynaklardan, teklif karşılaştırması yalnızca sizin girişlerinizden yapılır.
            </p>
          </div>
        </div>
        <div className="text-left sm:text-right">
          <span className="font-serif text-[1.7rem]">{formatCurrency(totalDeviation)}</span>
          <span className="ml-1 text-[0.72rem] text-ink-2">/ ay sinyal</span>
        </div>
      </div>

      <SourceStamp>
        KAYNAK · Kendi faturalarınız + sentetik bağımsız endeks · FIREWALL ✓
      </SourceStamp>
    </section>
  );
}

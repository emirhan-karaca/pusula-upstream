import Link from "next/link";
import { ArrowUpRight, ChevronRight, ShieldCheck } from "lucide-react";
import { Suspense } from "react";

import { SpendChart } from "@/components/charts/spend-chart";
import { ProductCostList } from "@/components/overview/product-cost-list";
import { DashboardSkeleton } from "@/components/shared/dashboard-skeleton";
import { PageIntro } from "@/components/shared/page-intro";
import { SectionLabel } from "@/components/shared/section-label";
import { SourceStamp } from "@/components/shared/source-stamp";
import { StatusPill } from "@/components/shared/status-pill";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { api } from "@/lib/api";
import {
  calculateMonthlyCost,
  formatCurrency,
  formatPercent,
} from "@/lib/format";
import { productMeta } from "@/lib/mock";
import { cn } from "@/lib/utils";
import { workspaceRequest } from "@/lib/workspace-server";

export default function OverviewPage() {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <OverviewContent />
    </Suspense>
  );
}

async function OverviewContent() {
  const data = await api.overview.get(await workspaceRequest());
  if (data.mode !== "demo") {
    return (
      <section className="flex flex-col gap-6">
        <PageIntro
          eyebrow="SATIN ALMA KAYITLARI"
          title={data.invoiceCount === 0 ? "İlk faturanızı ekleyin." : data.invoiceCount + " onaylanmış faturanız var."}
          description="Bu oturumda onaylanan faturalar satın alma geçmişinizde görünür."
        />
        <div className="flex flex-wrap gap-2">
          <Link href="/capture?type=invoice" className={cn(buttonVariants(), "rounded-full")}>
            {data.mode === "synthetic" ? "Sentetik faturayı aç" : "Faturayı yükle"}
          </Link>
          <Link href="/purchases" className={cn(buttonVariants({ variant: "outline" }), "rounded-full")}>Satın alma geçmişi</Link>
        </div>
      </section>
    );
  }
  const currentSpend = data.monthlySpend.at(-1)!.value;
  const previousSpend = data.monthlySpend.at(-2)!.value;
  const monthChange = (currentSpend / previousSpend - 1) * 100;

  return (
    <section className="flex flex-col gap-7">
      <PageIntro
        eyebrow={
          <span className="flex items-center gap-2">
            <span className="grid size-[22px] place-items-center rounded-full bg-ink">
              <span className="size-1.5 rounded-full bg-[var(--lime)]" />
            </span>
            UZMANINIZDAN · KASIM 2026 ÖZETİ
          </span>
        }
        title={
          <>
            {productMeta.userName}, bu ay{" "}
            <em className="text-opportunity">iki alımınızda</em> iyileştirme
            fırsatı görüyorum.
          </>
        }
        description="Faturalarınızı okuyup fiyatlarınızı bağımsız piyasa göstergeleriyle karşılaştırıyorum. Aldığınız teklifleri toplam maliyetle kıyaslıyorum. Sizin adınıza kimseyle iletişime geçmem; başka işletmelerin verisini kullanmam."
      />

      <div className="grid overflow-hidden rounded-[1.25rem] border border-line bg-line md:grid-cols-3 md:gap-px">
        <div className="flex min-h-[290px] flex-col gap-3.5 bg-surface p-5.5">
          <SectionLabel>01 · Sizin için ne yapıyorum</SectionLabel>
          {[
            ["Okudum", "6 fatura · 6 ürün · Haziran–Kasım"],
            ["Karşılaştırdım", "5 ürünü bağımsız referansla · 1 üründe endeks yok"],
            ["Bekliyorum", "Süt için aldığınız yeni teklif"],
          ].map(([title, text]) => (
            <div key={title} className="border-b border-line/70 pb-3">
              <div className="font-serif text-[1.25rem] leading-tight">{title}</div>
              <div className="mt-1 text-[0.78rem] leading-5 text-ink-2">{text}</div>
            </div>
          ))}
          <Link
            href="/privacy"
            className="mt-auto text-[0.76rem] underline underline-offset-4"
          >
            Hangi verileri kullanıyorum?
          </Link>
        </div>

        <div className="flex min-h-[290px] flex-col gap-3 bg-surface p-5.5">
          <SectionLabel>02 · Nerede fırsat var</SectionLabel>
          {data.opportunities.map((opportunity) => (
            <Link
              key={opportunity.id}
              href={"/opportunities/" + opportunity.id}
              className="flex items-center gap-3 rounded-[0.9rem] border border-opportunity/15 bg-opportunity-soft/55 p-3.5 transition-colors hover:border-opportunity/50"
            >
              <div className="min-w-0 flex-1">
                <div className="truncate text-[0.86rem] font-semibold">
                  {opportunity.productName}
                </div>
                <div className="mt-1 text-[0.7rem] text-ink-2">
                  ≈ {formatCurrency(opportunity.deviationAmount)}/ay referans üzeri
                </div>
              </div>
              <span className="font-serif text-[1.8rem] text-opportunity">
                {formatPercent(opportunity.deviationPercent)}
              </span>
            </Link>
          ))}
          <p className="text-[0.7rem] leading-[1.45] text-ink-2">
            Fiyatınızın bağımsız referansa göre sapması. Bu bir inceleme
            sinyalidir, tasarruf değildir.
          </p>
          <Link
            href="/opportunities"
            className={cn(buttonVariants({ variant: "outline" }), "mt-auto w-fit rounded-full")}
          >
            Fırsatları incele <ChevronRight className="size-3.5" />
          </Link>
        </div>

        <div className="flex min-h-[290px] flex-col gap-3.5 bg-surface p-5.5">
          <SectionLabel>03 · Ne kadar tasarruf edebilirim</SectionLabel>
          <div>
            <span className="rounded bg-success-soft px-2 py-1 font-mono text-[0.58rem] tracking-[0.08em] text-success">
              POTANSİYEL · TEKLİFE DAYALI
            </span>
            <div className="mt-3 font-serif text-[1.8rem] leading-tight">
              {data.potentialSavingMonthly === undefined
                ? "Henüz hesaplanmadı"
                : formatCurrency(data.potentialSavingMonthly) + "/ay"}
            </div>
            <p className="mt-1 text-[0.75rem] leading-5 text-ink-2">
              {data.potentialSavingYearly === undefined
                ? "Tasarruf sizin aldığınız karşılaştırılabilir tekliflerle hesaplanır."
                : "Aynı koşullarla yılda " + formatCurrency(data.potentialSavingYearly) + " potansiyel."}
            </p>
          </div>
          <div className="border-t border-line/70 pt-3.5">
            <span className="rounded bg-ink px-2 py-1 font-mono text-[0.58rem] tracking-[0.08em] text-paper">
              GERÇEKLEŞEN · FATURAYLA DOĞRULANDI
            </span>
            <div className="mt-3 flex items-baseline gap-2">
              <span className="font-serif text-[2.25rem] leading-none">{formatCurrency(data.realizedSaving)}</span>
              <span className="text-[0.78rem] text-ink-2">Ekim–Kasım</span>
            </div>
            <p className="mt-1 text-[0.7rem] text-ink-2">
              Kahve çekirdeği · tedarikçi değişikliği sonrası
            </p>
          </div>
          <Link
            href="/purchases?product=kahve"
            className="mt-auto text-[0.76rem] underline underline-offset-4"
          >
            Hesabı gör
          </Link>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card className="rounded-[1.25rem] border-line bg-surface shadow-none">
          <CardContent className="p-5.5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <SectionLabel>Kasım satın alma tutarı</SectionLabel>
                <div className="mt-2 flex items-baseline gap-2">
                  <span className="font-serif text-[2.75rem] leading-none">
                    {new Intl.NumberFormat("tr-TR").format(currentSpend)}
                  </span>
                  <span className="text-[0.8rem] text-ink-2">TL</span>
                </div>
              </div>
              <span className="rounded-full bg-paper px-3 py-1.5 text-[0.7rem] text-ink-2">
                Ekim’e göre {formatPercent(monthChange)}
              </span>
            </div>
            <SpendChart data={data.monthlySpend} />
            <p className="border-t border-line/70 pt-3 text-[0.72rem] leading-5 text-ink-2">
              Referansın üzerindeki harcama{" "}
              <strong className="text-ink">≈ {formatCurrency(data.referenceOverspend)}/ay</strong> — inceleme
              sinyali, tasarruf değildir.
            </p>
          </CardContent>
        </Card>

        <Card className="rounded-[1.25rem] border-line bg-surface shadow-none">
          <CardContent className="p-5.5">
            <SectionLabel className="mb-2">Kalem bazında aylık maliyet</SectionLabel>
            <ProductCostList products={data.products} />
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <div className="flex min-h-[250px] flex-col gap-3 rounded-[1.25rem] bg-ink p-6 text-paper">
          <div className="flex items-center gap-2 font-mono text-[0.64rem] tracking-[0.1em] text-[var(--lime)]">
            <span className="size-2 animate-pulse rounded-full bg-[var(--lime)]" />
            SIRADAKİ ADIM
          </div>
          <div className="font-serif text-[1.85rem] leading-[1.08]">
            Son faturanızı ekleyin
          </div>
          <p className="max-w-lg text-[0.82rem] leading-6 text-white/70">
            Boğaz Gıda’dan gelen 28 Kasım faturası henüz işlenmedi. Fotoğrafını
            çekin; ürünleri ve fiyatları ben çıkarayım.
          </p>
          <Link
            href="/capture?type=invoice"
            className={cn(
              buttonVariants(),
              "mt-auto w-fit rounded-full bg-[var(--lime)] px-5 text-ink hover:bg-[var(--lime)]/90",
            )}
          >
            Faturayı yükle <ArrowUpRight className="size-4" />
          </Link>
        </div>

        <Card className="rounded-[1.25rem] border-line bg-surface shadow-none">
          <CardContent className="flex h-full flex-col p-5.5">
            <SectionLabel>Uzmanın son çalışmaları</SectionLabel>
            <div className="mt-2 space-y-0.5">
              {data.activity.slice(0, 4).map((event) => (
                <div key={event.id} className="flex gap-2.5 border-b border-line/60 py-2.5">
                  <span className="mt-0.5 grid size-5 place-items-center rounded-full bg-success-soft text-success">
                    <ShieldCheck className="size-3" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-[0.78rem] leading-5">{event.message}</p>
                    <p className="mt-0.5 font-mono text-[0.6rem] text-ink-3">
                      {event.actor} · {event.time}
                    </p>
                  </div>
                </div>
              ))}
            </div>
            <Link
              href="/expert"
              className="mt-auto pt-3 text-[0.76rem] underline underline-offset-4"
            >
              Uzmana soru sorun
            </Link>
          </CardContent>
        </Card>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <SourceStamp>KAYNAK · Kendi faturalarınız + sentetik bağımsız endeks</SourceStamp>
        <div className="flex flex-wrap gap-2">
          {data.products.slice(0, 3).map((product) => (
            <div key={product.id} className="flex items-center gap-2 text-xs">
              <StatusPill status={product.status} label={product.statusLabel} />
              <span className="hidden text-ink-2 sm:inline">
                {formatCurrency(calculateMonthlyCost(product))}/ay
              </span>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

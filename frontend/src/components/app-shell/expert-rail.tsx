"use client";

import Link from "next/link";

import { ActivityRow } from "@/components/shared/activity-row";
import { BrandMark } from "@/components/shared/brand-mark";
import { SectionLabel } from "@/components/shared/section-label";
import { useDemo } from "@/components/providers/demo-provider";
import { cn } from "@/lib/utils";

export function ExpertRail() {
  const { activity, isBusy, busyLabel, mode } = useDemo();

  return (
    <aside className="sticky top-0 hidden h-dvh w-[320px] shrink-0 flex-col overflow-y-auto border-l border-line bg-paper-deep px-4.5 py-5.5 min-[1440px]:flex">
      <div className="flex items-center gap-2.5">
        <BrandMark className="border-ink bg-ink text-paper" />
        <div>
          <div className="font-serif text-[1.25rem] leading-none">Uzman masası</div>
          <p className="mt-1 text-[0.68rem] leading-4 text-ink-2">
            Ne yaptığımı ve neden yaptığımı görün
          </p>
        </div>
      </div>

      <div className="mt-4 rounded-2xl bg-ink p-3.5 text-paper">
        <div className="flex items-center gap-2 font-mono text-[0.62rem] tracking-[0.1em] text-white/55">
          <span
            className={cn(
              "size-2 rounded-full bg-success-muted",
              isBusy && "animate-pulse bg-[var(--lime)]",
            )}
          />
          ŞU AN
        </div>
        <p className="mt-1.5 text-[0.78rem] leading-5">{busyLabel}</p>
      </div>

      <div className="mt-4">
        <SectionLabel>Çalışma günlüğü</SectionLabel>
        <div className="mt-1">
          {activity.slice(0, 10).map((event) => (
            <ActivityRow key={event.id} event={event} compact />
          ))}
          {!activity.length ? <p className="py-2 text-xs text-ink-2">Bu oturumda henüz işlem yok.</p> : null}
        </div>
      </div>

      <div className="mt-auto space-y-2 border-t border-line-strong pt-3 text-[0.68rem] leading-4 text-ink-2">
        <p>{mode === "demo" ? "Sentetik demo akışı" : "Bu oturumda alınan backend olayları"}</p>
        <Link href="/expert" className="inline-block text-ink underline underline-offset-4">
          Uzman masasını aç
        </Link>
      </div>
    </aside>
  );
}

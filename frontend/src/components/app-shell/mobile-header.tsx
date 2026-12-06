"use client";

import Link from "next/link";
import { LockKeyhole } from "lucide-react";

import { BrandMark } from "@/components/shared/brand-mark";
import { productMeta } from "@/lib/mock";
import { useDemo } from "@/components/providers/demo-provider";
import { cn } from "@/lib/utils";

export function MobileHeader() {
  const { isBusy, mode } = useDemo();

  return (
    <header className="sticky top-0 z-40 flex h-[58px] items-center gap-2.5 bg-ink px-4 text-paper lg:hidden">
      <BrandMark className="size-7 text-paper" />
      <div className="min-w-0">
        <div className="truncate font-serif text-[1.25rem] leading-none">
          {productMeta.name}
        </div>
        <div className="mt-1 truncate text-[0.63rem] text-white/50">
          {mode === "demo" ? productMeta.businessName : "Satın alma çalışma alanı"}
        </div>
      </div>
      <Link
        href="/expert"
        className="ml-auto flex h-8 items-center gap-1.5 rounded-full border border-white/10 bg-white/5 px-3 text-[0.68rem]"
      >
        <span
          className={cn(
            "size-1.5 rounded-full bg-success-muted",
            isBusy && "animate-pulse bg-[var(--lime)]",
          )}
        />
        {isBusy ? "Çalışıyor" : "Hazır"}
      </Link>
      <Link
        href="/privacy"
        aria-label="Gizlilik merkezi"
        className="grid size-8 place-items-center rounded-full border border-white/10 bg-white/5"
      >
        <LockKeyhole className="size-3.5 text-[var(--lime)]" />
      </Link>
    </header>
  );
}

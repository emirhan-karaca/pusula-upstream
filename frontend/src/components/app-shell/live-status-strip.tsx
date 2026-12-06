"use client";

import { LoaderCircle } from "lucide-react";

import { useDemo } from "@/components/providers/demo-provider";

export function LiveStatusStrip() {
  const { isBusy, busyLabel } = useDemo();
  if (!isBusy) return null;

  return (
    <div className="sticky top-[58px] z-30 flex items-center gap-2.5 bg-ink px-4 py-2.5 text-[0.78rem] text-paper lg:top-0 min-[1440px]:hidden">
      <LoaderCircle className="size-3.5 animate-spin text-[var(--lime)]" />
      {busyLabel}
    </div>
  );
}

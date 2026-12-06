import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export function SectionLabel({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "font-mono text-[0.68rem] font-medium tracking-[0.12em] text-ink-3 uppercase",
        className,
      )}
    >
      {children}
    </div>
  );
}

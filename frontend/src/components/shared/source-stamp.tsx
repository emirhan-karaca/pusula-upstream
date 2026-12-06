import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export function SourceStamp({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex w-fit rounded-md border border-dashed border-line-strong px-2.5 py-1.5 font-mono text-[0.64rem] leading-4 text-ink-2",
        className,
      )}
    >
      {children}
    </span>
  );
}

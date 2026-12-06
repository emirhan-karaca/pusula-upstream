import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { SectionLabel } from "@/components/shared/section-label";

export function PageIntro({
  eyebrow,
  title,
  description,
  children,
  className,
}: {
  eyebrow: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn("flex max-w-4xl flex-col gap-3", className)}>
      <SectionLabel>{eyebrow}</SectionLabel>
      <h1 className="font-serif text-[2.2rem] leading-[1.02] font-normal tracking-[-0.02em] text-balance text-ink sm:text-[2.8rem] xl:text-[3.25rem]">
        {title}
      </h1>
      {description ? (
        <p className="max-w-2xl text-[0.98rem] leading-7 text-ink-2 text-pretty">
          {description}
        </p>
      ) : null}
      {children}
    </header>
  );
}

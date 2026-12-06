import type { ProductStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const statusClassName: Record<ProductStatus, string> = {
  signal: "bg-opportunity-soft text-opportunity",
  realized: "bg-success-soft text-success",
  aligned: "bg-paper-deep text-ink-2",
  "no-index": "bg-paper-deep text-ink-2",
};

export function StatusPill({
  status,
  label,
  className,
}: {
  status: ProductStatus;
  label: string;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex min-h-6 items-center rounded-full px-2.5 py-1 text-[0.68rem] leading-none font-medium whitespace-nowrap",
        statusClassName[status],
        className,
      )}
    >
      {label}
    </span>
  );
}

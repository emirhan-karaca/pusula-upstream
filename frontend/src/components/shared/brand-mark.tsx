import { cn } from "@/lib/utils";

export function BrandMark({ className }: { className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "grid size-8 shrink-0 place-items-center rounded-full border-[1.5px] border-current",
        className,
      )}
    >
      <span className="size-2.5 rounded-full bg-[var(--lime)]" />
    </span>
  );
}

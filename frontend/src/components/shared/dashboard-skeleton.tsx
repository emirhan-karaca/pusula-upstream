import { Skeleton } from "@/components/ui/skeleton";

export function DashboardSkeleton() {
  return (
    <div className="space-y-6" aria-label="Sayfa yükleniyor" aria-busy="true">
      <div className="space-y-3">
        <Skeleton className="h-3 w-44 bg-line" />
        <Skeleton className="h-14 w-full max-w-2xl bg-line" />
        <Skeleton className="h-5 w-full max-w-xl bg-line" />
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        {Array.from({ length: 3 }).map((_, index) => (
          <Skeleton key={index} className="h-72 rounded-[1.25rem] bg-line" />
        ))}
      </div>
    </div>
  );
}

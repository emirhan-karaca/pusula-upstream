import { Suspense } from "react";

import { CaptureFlow } from "@/components/capture/capture-flow";
import { DashboardSkeleton } from "@/components/shared/dashboard-skeleton";

type CaptureProps = { searchParams: Promise<{ type?: string }> };

export default function CapturePage(props: CaptureProps) {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <CaptureContent {...props} />
    </Suspense>
  );
}

async function CaptureContent({ searchParams }: CaptureProps) {
  const { type } = await searchParams;
  return <CaptureFlow key={type ?? "pick"} initialType={type} />;
}

import { notFound } from "next/navigation";
import { Suspense } from "react";

import { OpportunityWorkspace } from "@/components/opportunities/opportunity-workspace";
import { DashboardSkeleton } from "@/components/shared/dashboard-skeleton";
import { api } from "@/lib/api";

type OpportunityProps = { params: Promise<{ id: string }> };

export default function OpportunityPage(props: OpportunityProps) {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <OpportunityContent {...props} />
    </Suspense>
  );
}

async function OpportunityContent({ params }: OpportunityProps) {
  const { id } = await params;
  const data = await api.opportunities.get(id);

  if (!data) notFound();

  return <OpportunityWorkspace {...data} />;
}

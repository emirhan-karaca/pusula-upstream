import { Suspense } from "react";

import { PrivacyCenter } from "@/components/privacy/privacy-center";
import { DashboardSkeleton } from "@/components/shared/dashboard-skeleton";
import { api } from "@/lib/api";
import { workspaceRequest } from "@/lib/workspace-server";

export default function PrivacyPage() {
  return (
    <Suspense fallback={<DashboardSkeleton />}>
      <PrivacyContent />
    </Suspense>
  );
}

async function PrivacyContent() {
  const data = await api.privacy.get(await workspaceRequest());
  return <PrivacyCenter {...data} />;
}

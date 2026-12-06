import { Suspense, type ReactNode } from "react";
import { connection } from "next/server";
import { IndustrialWorkspace } from "@/features/industrial/context";
import { IndustrialShell } from "@/features/industrial/components/shell";
import { CampaignAgent } from "@/features/industrial/campaign-agent";
import "./industrial.css";

async function WorkspaceLayout({ children }: { children: ReactNode }) {
  await connection();
  const setting = process.env.INDUSTRIAL_DATA_MODE;
  const qaSetting = process.env.PUSULA_DOCUMENT_QA_URL;
  const live = setting === "live";
  const qaUrl = !live && qaSetting && /^http:\/\/(?:127\.0\.0\.1|localhost):\d{1,5}\/local-qa$/.test(qaSetting) ? qaSetting : undefined;
  const mode =
    setting === "mock" || (setting === undefined && process.env.NEXT_PUBLIC_USE_MOCK_API === "true")
      ? "mock"
      : "api";
  return (
    <IndustrialWorkspace mode={mode} requireLive={live}
      apiBase={process.env.INDUSTRIAL_API_BASE_URL ?? (live ? "/" : undefined)} qaUrl={qaUrl}>
      <CampaignAgent><IndustrialShell>{children}</IndustrialShell></CampaignAgent>
    </IndustrialWorkspace>
  );
}
export const metadata = {
  title: { absolute: "Pusula · Sanayi satın alma" },
  description: "Malzeme ihtiyacı, tedarikçi görüşmeleri ve satın alma kararları.",
};
export default function Layout({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<main className="ix-initial">Çalışma alanı açılıyor…</main>}>
      <WorkspaceLayout>{children}</WorkspaceLayout>
    </Suspense>
  );
}

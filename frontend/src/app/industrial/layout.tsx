import { Suspense, type ReactNode } from "react";
import { connection } from "next/server";
import { cookies } from "next/headers";
import { IndustrialWorkspace } from "@/features/industrial/context";
import { IndustrialShell } from "@/features/industrial/components/shell";
import { CampaignAgent } from "@/features/industrial/campaign-agent";
import "./industrial.css";
import { workspaceModeCookie } from "@/features/industrial/workspace-mode";

async function WorkspaceLayout({ children }: { children: ReactNode }) {
  await connection();
  const setting = process.env.INDUSTRIAL_DATA_MODE;
  const qaSetting = process.env.PUSULA_DOCUMENT_QA_URL;
  const preferred = (await cookies()).get(workspaceModeCookie)?.value;
  const defaultMode =
    setting === "mock" || (setting === undefined && process.env.NEXT_PUBLIC_USE_MOCK_API === "true")
      ? "mock"
      : "api";
  const mode = preferred === "demo" ? "mock" : preferred === "live" ? "api" : defaultMode;
  const live = mode === "api" && (setting === "live" || preferred === "live");
  const qaUrl = mode === "api" && !live && qaSetting && /^http:\/\/(?:127\.0\.0\.1|localhost):\d{1,5}\/local-qa$/.test(qaSetting) ? qaSetting : undefined;
  return (
    <IndustrialWorkspace key={mode} mode={mode} requireLive={live}
      apiBase={mode === "api" ? process.env.INDUSTRIAL_API_BASE_URL ?? (live ? "/" : undefined) : undefined} qaUrl={qaUrl}>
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

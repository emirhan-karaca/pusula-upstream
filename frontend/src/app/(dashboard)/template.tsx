import type { ReactNode } from "react";

import { PageMotion } from "@/components/shared/page-motion";

export default function DashboardTemplate({ children }: { children: ReactNode }) {
  return <PageMotion>{children}</PageMotion>;
}

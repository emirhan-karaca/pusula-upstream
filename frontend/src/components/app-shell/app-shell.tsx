"use client";

import { Suspense, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";

import { DemoProvider, useDemo } from "@/components/providers/demo-provider";
import { DemoBanner } from "@/components/app-shell/demo-banner";
import { DemoGuide } from "@/components/app-shell/demo-guide";
import { ExpertRail } from "@/components/app-shell/expert-rail";
import { LiveStatusStrip } from "@/components/app-shell/live-status-strip";
import { MobileHeader } from "@/components/app-shell/mobile-header";
import { MobileNav } from "@/components/app-shell/mobile-nav";
import { Sidebar } from "@/components/app-shell/sidebar";

function ShellContent({ children }: { children: ReactNode }) {
  const { mode, toast } = useDemo();

  return (
    <div className="min-h-dvh bg-paper text-ink">
      <div className="mx-auto flex min-h-dvh w-full max-w-[1800px] bg-paper shadow-[0_0_0_1px_rgba(20,32,27,.04)]">
        <Suspense fallback={<aside className="hidden w-[248px] shrink-0 bg-ink lg:block" />}>
          <Sidebar />
        </Suspense>
        <div className="flex min-w-0 flex-1 flex-col">
          <MobileHeader />
          <DemoBanner />
          <LiveStatusStrip />
          <main className="flex-1">
            <div className="mx-auto w-full max-w-[1120px] px-4 pt-6 pb-28 sm:px-6 lg:px-10 lg:pt-9 lg:pb-32">
              {children}
            </div>
          </main>
        </div>
        <ExpertRail />
      </div>
      <Suspense fallback={null}>
        <MobileNav />
      </Suspense>
      {mode === "demo" ? <DemoGuide /> : null}
      <AnimatePresence>
        {toast ? (
          <motion.div
            initial={{ opacity: 0, y: -12, x: "-50%" }}
            animate={{ opacity: 1, y: 0, x: "-50%" }}
            exit={{ opacity: 0, y: -10, x: "-50%" }}
            role="status"
            className="fixed top-4 left-1/2 z-[70] rounded-full bg-ink px-4 py-2.5 text-[0.78rem] text-paper shadow-xl"
          >
            {toast}
          </motion.div>
        ) : null}
      </AnimatePresence>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <DemoProvider>
      <ShellContent>{children}</ShellContent>
    </DemoProvider>
  );
}

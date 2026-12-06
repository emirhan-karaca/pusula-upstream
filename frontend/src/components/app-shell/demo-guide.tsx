"use client";

import { useState } from "react";
import { Check, Presentation } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

import { Button } from "@/components/ui/button";
import { demoSteps } from "@/lib/mock";
import { useDemo } from "@/components/providers/demo-provider";
import { cn } from "@/lib/utils";

export function DemoGuide() {
  const [open, setOpen] = useState(false);
  const { completedSteps } = useDemo();
  const complete = completedSteps.size;

  return (
    <div className="fixed right-4 bottom-[84px] z-50 flex flex-col items-end gap-2 lg:bottom-4 min-[1440px]:right-[340px]">
      <AnimatePresence>
        {open ? (
          <motion.div
            initial={{ opacity: 0, y: 10, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.98 }}
            className="w-[300px] max-w-[calc(100vw-2rem)] rounded-[1.2rem] border border-line-strong bg-surface p-4 shadow-[0_24px_60px_rgba(20,32,27,.2)]"
          >
            <div className="mb-2 flex items-center justify-between">
              <span className="font-mono text-[0.64rem] tracking-[0.1em] text-ink-3">
                JÜRİ SENARYOSU
              </span>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="text-[0.72rem] text-ink-2 underline underline-offset-4"
              >
                Kapat
              </button>
            </div>
            <div className="space-y-0.5">
              {demoSteps.map((step, index) => {
                const done = completedSteps.has(index);
                const current = !done && index === complete;
                return (
                  <div
                    key={step}
                    className={cn(
                      "flex items-center gap-2.5 rounded-lg px-1.5 py-1.5 text-[0.76rem]",
                      current && "bg-paper",
                    )}
                  >
                    <span
                      className={cn(
                        "grid size-[22px] shrink-0 place-items-center rounded-full border border-line-strong font-mono text-[0.62rem]",
                        done && "border-success bg-success text-white",
                        current && "border-[var(--lime)] bg-[var(--lime)] text-ink",
                      )}
                    >
                      {done ? <Check className="size-3" /> : index + 1}
                    </span>
                    <span className={cn(current && "font-semibold")}>{step}</span>
                  </div>
                );
              })}
            </div>
          </motion.div>
        ) : null}
      </AnimatePresence>
      <Button
        type="button"
        onClick={() => setOpen((current) => !current)}
        className="h-10 rounded-full border border-ink bg-ink px-4 text-[0.72rem] text-paper shadow-[0_10px_24px_rgba(20,32,27,.25)] hover:bg-ink/90"
      >
        <Presentation className="size-3.5 text-[var(--lime)]" />
        <span className="font-mono text-[var(--lime)]">{complete}/9</span>
        Jüri senaryosu
      </Button>
    </div>
  );
}

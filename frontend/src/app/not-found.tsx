import Link from "next/link";
import { ArrowLeft } from "lucide-react";

import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export default function NotFound() {
  return (
    <main className="grid min-h-dvh place-items-center bg-paper px-6 text-ink">
      <div className="max-w-lg text-center">
        <div className="font-mono text-[0.65rem] tracking-[.12em] text-ink-3">404 · KAYIT YOK</div>
        <h1 className="mt-4 font-serif text-5xl">Bu sayfayı bulamadım.</h1>
        <p className="mt-4 text-sm leading-6 text-ink-2">
          Bağlantı eski olabilir veya aradığınız fırsat bu demo verisinde bulunmuyor.
        </p>
        <Link href="/industrial/briefing" className={cn(buttonVariants(), "mt-7 h-10 rounded-full px-5")}>
          <ArrowLeft className="size-3.5" /> Özete dön
        </Link>
      </div>
    </main>
  );
}

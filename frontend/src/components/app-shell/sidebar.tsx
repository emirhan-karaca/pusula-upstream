"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { LockKeyhole } from "lucide-react";

import { BrandMark } from "@/components/shared/brand-mark";
import { productMeta, navigation } from "@/lib/mock";
import { cn } from "@/lib/utils";
import { useDemo } from "@/components/providers/demo-provider";

function isActive(pathname: string, href: string) {
  if (href === "/overview") return pathname === "/" || pathname === href;
  return pathname.startsWith(href);
}

export function Sidebar() {
  const pathname = usePathname();
  const { isBusy, busyLabel, mode } = useDemo();

  return (
    <aside className="sticky top-0 hidden h-dvh w-[248px] shrink-0 flex-col bg-ink px-3.5 py-6 text-paper lg:flex">
      <div className="flex items-center gap-2.5 px-2.5">
        <BrandMark className="text-paper" />
        <span className="font-serif text-[1.55rem] leading-none tracking-[-0.02em]">
          {productMeta.name}
        </span>
        <span className="ml-auto rounded-full border border-white/15 px-1.5 py-0.5 font-mono text-[0.55rem] tracking-[0.08em] text-white/50">
          {productMeta.nameStatus}
        </span>
      </div>

      <div className="mx-2.5 mt-6 border-y border-white/10 py-3">
        <div className="text-[0.84rem] font-medium">{mode === "demo" ? productMeta.businessName : "Satın alma çalışma alanı"}</div>
        <div className="mt-1 text-[0.7rem] leading-4 text-white/50">
          {mode === "demo" ? productMeta.businessDetail : mode === "synthetic" ? "Sentetik görsel analizi" : "Yerel belge işleme"}
        </div>
      </div>

      <nav className="mt-4 flex flex-col gap-0.5" aria-label="Ana navigasyon">
        {navigation.map((item) => {
          const active = isActive(pathname, item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "group flex h-[42px] items-center gap-3 rounded-[0.65rem] px-3 text-[0.88rem] text-white/58 transition-colors hover:bg-white/[0.07] hover:text-paper",
                active && "bg-white/10 text-paper",
              )}
            >
              <span
                className={cn(
                  "font-mono text-[0.68rem] text-white/35",
                  active && "text-[var(--lime)]",
                )}
              >
                {item.number}
              </span>
              <span className="flex-1">{item.label}</span>
              {mode === "demo" && "badge" in item ? (
                <span className="grid size-5 place-items-center rounded-full bg-[var(--lime)] text-[0.64rem] font-semibold text-ink">
                  {item.badge}
                </span>
              ) : null}
            </Link>
          );
        })}
      </nav>

      <div className="mt-auto flex flex-col gap-2.5">
        <Link
          href="/expert"
          className="rounded-[0.9rem] border border-white/10 bg-white/[0.035] p-3.5 transition-colors hover:bg-white/[0.07]"
        >
          <div className="flex items-center gap-2 font-mono text-[0.64rem] tracking-[0.1em] text-white/55">
            <span
              className={cn(
                "size-2 rounded-full bg-success-muted",
                isBusy && "animate-pulse bg-[var(--lime)]",
              )}
            />
            UZMAN · {isBusy ? "ÇALIŞIYOR" : "HAZIR"}
          </div>
          <p className="mt-2 text-[0.78rem] leading-5 text-paper/90">{busyLabel}</p>
        </Link>
        <Link
          href="/privacy"
          className="flex items-center gap-2 px-2.5 py-1 text-[0.7rem] leading-4 text-white/55 transition-colors hover:text-paper"
        >
          <LockKeyhole className="size-4 text-[var(--lime)]" />
          Firewall açık · verileriniz yalnızca sizin
        </Link>
      </div>
    </aside>
  );
}

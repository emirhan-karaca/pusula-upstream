"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Plus } from "lucide-react";

import { cn } from "@/lib/utils";

const leftTabs = [
  { href: "/overview", label: "Özet" },
  { href: "/purchases", label: "Alımlar" },
];

const rightTabs = [
  { href: "/opportunities", label: "Fırsatlar" },
  { href: "/expert", label: "Uzman" },
];

function Tab({ href, label, pathname }: { href: string; label: string; pathname: string }) {
  const active = pathname.startsWith(href);
  return (
    <Link
      href={href}
      className={cn(
        "flex h-full flex-col items-center justify-center gap-1 text-[0.68rem] font-medium text-ink-3",
        active && "text-ink",
      )}
    >
      <span className={cn("size-1 rounded-full bg-transparent", active && "bg-ink")} />
      {label}
    </Link>
  );
}

export function MobileNav() {
  const pathname = usePathname();

  return (
    <nav className="fixed inset-x-0 bottom-0 z-40 grid h-[68px] grid-cols-[1fr_1fr_76px_1fr_1fr] items-center border-t border-line bg-surface/95 px-1.5 backdrop-blur-lg lg:hidden">
      {leftTabs.map((tab) => (
        <Tab key={tab.href} {...tab} pathname={pathname} />
      ))}
      <Link
        href="/capture"
        aria-label="Kayıt ekle"
        className="mx-auto -mt-7 grid size-[58px] place-items-center rounded-full border-4 border-paper bg-ink text-[var(--lime)] shadow-[0_8px_22px_rgba(20,32,27,.28)]"
      >
        <Plus className="size-7" strokeWidth={1.8} />
      </Link>
      {rightTabs.map((tab) => (
        <Tab key={tab.href} {...tab} pathname={pathname} />
      ))}
    </nav>
  );
}

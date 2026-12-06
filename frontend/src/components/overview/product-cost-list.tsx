import Link from "next/link";

import { StatusPill } from "@/components/shared/status-pill";
import {
  calculateMonthlyCost,
  formatCurrency,
} from "@/lib/format";
import type { Product } from "@/lib/types";

export function ProductCostList({ products }: { products: Product[] }) {
  const maxCost = Math.max(...products.map(calculateMonthlyCost));

  return (
    <div className="flex flex-col gap-0.5">
      {products.map((product) => {
        const cost = calculateMonthlyCost(product);
        return (
          <Link
            key={product.id}
            href={"/purchases?product=" + product.id}
            className="-mx-2 rounded-xl px-2 py-2.5 transition-colors hover:bg-paper"
          >
            <div className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-[0.82rem] font-medium">
                {product.name}
              </span>
              <StatusPill
                status={product.status}
                label={product.statusLabel}
                className="hidden sm:inline-flex"
              />
              <span className="min-w-[78px] text-right font-mono text-[0.72rem]">
                {formatCurrency(cost)}
              </span>
            </div>
            <div className="mt-2 h-1 overflow-hidden rounded-full bg-paper-deep">
              <div
                className="h-full rounded-full"
                style={{
                  width: Math.round((cost / maxCost) * 100) + "%",
                  background:
                    product.status === "signal"
                      ? "var(--opportunity)"
                      : product.status === "realized"
                        ? "var(--success)"
                        : "#8e968f",
                }}
              />
            </div>
          </Link>
        );
      })}
    </div>
  );
}

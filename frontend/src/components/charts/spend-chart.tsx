"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { MonthlySpend } from "@/lib/types";
import { formatCompactCurrency, formatCurrency } from "@/lib/format";

function ChartTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ value?: number }>;
}) {
  if (!active || !payload?.[0]?.value) return null;
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-lg">
      {formatCurrency(payload[0].value)}
    </div>
  );
}

export function SpendChart({ data }: { data: MonthlySpend[] }) {
  return (
    <div className="h-[190px] w-full" aria-label="Aylık satın alma tutarı grafiği">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 14, right: 2, left: -18, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--line)" strokeDasharray="2 6" />
          <XAxis
            dataKey="month"
            axisLine={false}
            tickLine={false}
            tick={{ fill: "var(--ink-2)", fontSize: 12 }}
            dy={8}
          />
          <YAxis
            axisLine={false}
            tickLine={false}
            tick={{ fill: "var(--ink-3)", fontSize: 10 }}
            tickFormatter={(value) => formatCompactCurrency(Number(value)).replace(" TL", "")}
            width={54}
          />
          <Tooltip cursor={{ fill: "rgba(20,32,27,.035)" }} content={<ChartTooltip />} />
          <Bar dataKey="value" radius={[8, 8, 3, 3]} maxBarSize={44}>
            {data.map((item, index) => (
              <Cell
                key={item.month}
                fill={index === data.length - 1 ? "var(--ink)" : "#cfc9bb"}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

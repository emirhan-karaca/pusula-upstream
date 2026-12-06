"use client";

import {
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { Product } from "@/lib/types";
import { formatDecimal } from "@/lib/format";

export function ProductHistoryChart({ product }: { product: Product }) {
  const firstPrice = product.history[0].price;
  const firstIndex = product.history[0].index;
  const data = product.history.map((item) => ({
    month: item.month,
    price: item.price,
    reference:
      item.index && firstIndex ? (firstPrice * item.index) / firstIndex : undefined,
  }));

  return (
    <div className="h-[230px] w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 10, right: 4, bottom: 0, left: -16 }}>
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
            width={54}
          />
          <Tooltip
            cursor={{ fill: "rgba(20,32,27,.035)" }}
            contentStyle={{
              background: "var(--surface)",
              border: "1px solid var(--line)",
              borderRadius: 10,
              fontSize: 12,
            }}
            formatter={(value) => [formatDecimal(Number(value)) + " " + product.unitLabel, ""]}
          />
          <Bar dataKey="price" radius={[7, 7, 3, 3]} maxBarSize={46}>
            {data.map((item, index) => (
              <Cell
                key={item.month}
                fill={
                  index === data.length - 1
                    ? product.status === "signal"
                      ? "var(--opportunity)"
                      : "var(--ink)"
                    : "#cbc5b6"
                }
              />
            ))}
          </Bar>
          {firstIndex ? (
            <Line
              type="monotone"
              dataKey="reference"
              stroke="var(--success)"
              strokeWidth={2}
              strokeDasharray="5 5"
              dot={false}
            />
          ) : null}
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

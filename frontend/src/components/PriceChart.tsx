"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { PricePoint } from "@/lib/api";

type Props = {
  points: PricePoint[];
};

function formatAxisDate(value: string) {
  const d = new Date(`${value}T00:00:00Z`);
  return d.toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

function formatMoney(value: number) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

export function PriceChart({ points }: Props) {
  if (points.length === 0) {
    return (
      <div className="flex h-[360px] items-center justify-center rounded-sm border border-dashed border-ink-700/80 bg-ink-900/40 text-sm text-ink-500">
        No prices in this window. Widen the date filter or import data.
      </div>
    );
  }

  const data = points.map((p) => ({ date: p.date, price: p.price }));

  return (
    <div className="chart-glow h-[360px] w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 12, right: 8, left: 0, bottom: 0 }}>
          <defs>
            <linearGradient id="priceFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#3ecf8e" stopOpacity={0.35} />
              <stop offset="100%" stopColor="#3ecf8e" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="rgba(232,238,247,0.08)" vertical={false} />
          <XAxis
            dataKey="date"
            tickFormatter={formatAxisDate}
            minTickGap={40}
            stroke="#6b7c99"
            tick={{ fill: "#a8b4c8", fontSize: 12 }}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            domain={["auto", "auto"]}
            tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
            stroke="#6b7c99"
            tick={{ fill: "#a8b4c8", fontSize: 12 }}
            axisLine={false}
            tickLine={false}
            width={52}
          />
          <Tooltip
            contentStyle={{
              background: "#111a2b",
              border: "1px solid rgba(232,238,247,0.12)",
              borderRadius: 4,
              fontFamily: "var(--font-mono)",
              fontSize: 12,
            }}
            labelFormatter={(label) => formatAxisDate(String(label))}
            formatter={(value: number) => [formatMoney(value), "Close"]}
          />
          <Area
            type="monotone"
            dataKey="price"
            stroke="#3ecf8e"
            strokeWidth={2}
            fill="url(#priceFill)"
            isAnimationActive
            animationDuration={700}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

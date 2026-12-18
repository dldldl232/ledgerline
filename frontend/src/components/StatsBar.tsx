"use client";

import type { SeriesStats } from "@/lib/api";

type Props = {
  stats: SeriesStats | null;
  loading: boolean;
};

function money(value: number | null | undefined) {
  if (value == null) return "—";
  const abs = Math.abs(value);
  const formatted = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(abs);
  return value < 0 ? `-${formatted}` : formatted;
}

function pct(value: number | null | undefined) {
  if (value == null) return "—";
  const sign = value >= 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}%`;
}

export function StatsBar({ stats, loading }: Props) {
  if (loading) {
    return (
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="loading-shimmer h-16 rounded-sm border border-ink-800" />
        ))}
      </div>
    );
  }

  if (!stats) return null;

  const up = (stats.change_pct ?? 0) >= 0;

  const items = [
    { label: "Open", value: money(stats.first_price) },
    { label: "Close", value: money(stats.last_price) },
    { label: "Low", value: money(stats.min_price) },
    { label: "High", value: money(stats.max_price) },
    {
      label: "Change",
      value: `${money(stats.change_abs)} (${pct(stats.change_pct)})`,
      tone: up ? "text-mint-400" : "text-coral-400",
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
      {items.map((item) => (
        <div
          key={item.label}
          className="border-l border-ink-700/80 pl-3"
        >
          <div className="text-[11px] uppercase tracking-[0.16em] text-ink-500">
            {item.label}
          </div>
          <div className={`mt-1 font-mono text-sm md:text-base ${item.tone ?? "text-ink-100"}`}>
            {item.value}
          </div>
        </div>
      ))}
    </div>
  );
}

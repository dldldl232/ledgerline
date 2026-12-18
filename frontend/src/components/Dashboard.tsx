"use client";

import { useEffect, useRef, useState, useTransition } from "react";

import { DateFilter } from "@/components/DateFilter";
import { ExplanationPanel } from "@/components/ExplanationPanel";
import { PriceChart } from "@/components/PriceChart";
import { StatsBar } from "@/components/StatsBar";
import {
  fetchPrices,
  fetchStats,
  streamExplanation,
  triggerImport,
  waitForImportJob,
  type PriceSeries,
  type SeriesStats,
} from "@/lib/api";

function daysAgoISO(days: number) {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

function todayISO() {
  return new Date().toISOString().slice(0, 10);
}

export function Dashboard() {
  const [start, setStart] = useState(daysAgoISO(90));
  const [end, setEnd] = useState(todayISO());
  const [appliedStart, setAppliedStart] = useState(daysAgoISO(90));
  const [appliedEnd, setAppliedEnd] = useState(todayISO());
  const [series, setSeries] = useState<PriceSeries | null>(null);
  const [stats, setStats] = useState<SeriesStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [explanation, setExplanation] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [explainError, setExplainError] = useState<string | null>(null);
  const [, startTransition] = useTransition();
  const abortRef = useRef<AbortController | null>(null);

  async function loadWindow(from: string, to: string) {
    setLoading(true);
    setError(null);
    try {
      const [priceData, statsData] = await Promise.all([
        fetchPrices(from, to),
        fetchStats(from, to),
      ]);
      startTransition(() => {
        setSeries(priceData);
        setStats(statsData);
      });
      if (priceData.count === 0) {
        setError(
          "No stored prices for this window. Import BTC history, then re-apply the filter.",
        );
      }
    } catch (err) {
      setSeries(null);
      setStats(null);
      setError(err instanceof Error ? err.message : "Failed to load prices");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadWindow(appliedStart, appliedEnd);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function applyFilter() {
    setAppliedStart(start);
    setAppliedEnd(end);
    setExplanation("");
    void loadWindow(start, end);
  }

  async function onImport() {
    setImporting(true);
    setError(null);
    try {
      const accepted = await triggerImport(365);
      const finished = await waitForImportJob(accepted.job_id);
      if (finished.status === "failed") {
        throw new Error(finished.error || "Import job failed");
      }
      await loadWindow(appliedStart, appliedEnd);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Import failed");
    } finally {
      setImporting(false);
    }
  }

  async function onExplain() {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setStreaming(true);
    setExplainError(null);
    setExplanation("");
    try {
      await streamExplanation(
        appliedStart,
        appliedEnd,
        (chunk) => setExplanation((prev) => prev + chunk),
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      setExplainError(err instanceof Error ? err.message : "Stream failed");
    } finally {
      setStreaming(false);
    }
  }

  const changeUp = (stats?.change_pct ?? 0) >= 0;

  return (
    <div className="relative mx-auto min-h-screen max-w-6xl px-5 pb-16 pt-10 md:px-8">
      <div className="pointer-events-none absolute inset-0 -z-10 bg-grid opacity-40" />

      <header className="animate-fade-up flex flex-wrap items-end justify-between gap-6 border-b border-ink-700/70 pb-8">
        <div>
          <p className="font-mono text-xs uppercase tracking-[0.28em] text-gold-400">
            Independent desk
          </p>
          <h1 className="mt-2 font-display text-5xl tracking-tight text-ink-100 md:text-6xl">
            Ledgerline
          </h1>
          <p className="mt-3 max-w-xl text-base text-ink-500">
            BTC-USD closes from a public feed, charted by date window, with a
            streaming narration grounded only in what you see.
          </p>
        </div>
        <div className="text-right">
          <div className="font-mono text-xs uppercase tracking-[0.18em] text-ink-500">
            Asset
          </div>
          <div className="mt-1 font-display text-3xl text-ink-100">BTC-USD</div>
          {stats?.last_price != null ? (
            <div
              className={`mt-1 font-mono text-sm ${changeUp ? "text-mint-400" : "text-coral-400"}`}
            >
              {changeUp ? "▲" : "▼"} window {stats.change_pct?.toFixed(2)}%
            </div>
          ) : null}
        </div>
      </header>

      <div className="animate-fade-up-delay mt-8 flex flex-wrap items-center justify-between gap-4">
        <DateFilter
          start={start}
          end={end}
          onStartChange={setStart}
          onEndChange={setEnd}
          onApply={applyFilter}
          disabled={loading || importing}
        />
        <button
          type="button"
          onClick={() => void onImport()}
          disabled={importing || loading}
          className="rounded-sm border border-ink-500/50 px-4 py-2 text-sm text-ink-300 transition hover:border-gold-400/50 hover:text-gold-400 disabled:opacity-50"
        >
          {importing ? "Importing…" : "Import 365d history"}
        </button>
      </div>

      <section className="animate-fade-up-delay-2 mt-8 border border-ink-700/70 bg-ink-900/40 p-5 shadow-panel md:p-6">
        <div className="mb-5 flex items-center justify-between gap-3">
          <h2 className="font-display text-2xl text-ink-100">Price series</h2>
          <span className="font-mono text-xs text-ink-500">
            {series ? `${series.count} closes` : "—"} · {appliedStart} → {appliedEnd}
          </span>
        </div>

        <StatsBar stats={stats} loading={loading} />

        <div className="mt-6">
          {loading ? (
            <div className="loading-shimmer h-[360px] rounded-sm border border-ink-800" />
          ) : (
            <PriceChart points={series?.points ?? []} />
          )}
        </div>

        {error ? (
          <p className="mt-4 border-l-2 border-coral-400 pl-3 text-sm text-coral-400">
            {error}
          </p>
        ) : null}
      </section>

      <div className="mt-6">
        <ExplanationPanel
          text={explanation}
          streaming={streaming}
          error={explainError}
          onExplain={() => void onExplain()}
          disabled={loading || !series || series.count === 0}
        />
      </div>

      <footer className="mt-10 border-t border-ink-800 pt-4 font-mono text-[11px] uppercase tracking-[0.14em] text-ink-500">
        Descriptive analytics only · no trading recommendations
      </footer>
    </div>
  );
}

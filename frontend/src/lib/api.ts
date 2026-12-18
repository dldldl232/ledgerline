export type PricePoint = {
  date: string;
  price: number;
  symbol: string;
};

export type PriceSeries = {
  symbol: string;
  start: string | null;
  end: string | null;
  count: number;
  points: PricePoint[];
};

export type SeriesStats = {
  symbol: string;
  count: number;
  start: string | null;
  end: string | null;
  first_price: number | null;
  last_price: number | null;
  min_price: number | null;
  max_price: number | null;
  change_abs: number | null;
  change_pct: number | null;
};

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8001";

function buildQuery(params: Record<string, string | undefined>) {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value) q.set(key, value);
  });
  const s = q.toString();
  return s ? `?${s}` : "";
}

export async function fetchPrices(start?: string, end?: string): Promise<PriceSeries> {
  const res = await fetch(
    `${API_BASE}/api/prices${buildQuery({ start, end, symbol: "BTC-USD" })}`,
    { cache: "no-store" },
  );
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || `Prices request failed (${res.status})`);
  }
  return res.json();
}

export async function fetchStats(start?: string, end?: string): Promise<SeriesStats> {
  const res = await fetch(
    `${API_BASE}/api/prices/stats${buildQuery({ start, end, symbol: "BTC-USD" })}`,
    { cache: "no-store" },
  );
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || `Stats request failed (${res.status})`);
  }
  return res.json();
}

export async function triggerImport(days = 365): Promise<void> {
  const res = await fetch(`${API_BASE}/api/import?days=${days}`, { method: "POST" });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || `Import failed (${res.status})`);
  }
}

export async function streamExplanation(
  start: string | undefined,
  end: string | undefined,
  onChunk: (text: string) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/explain/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ start, end, symbol: "BTC-USD" }),
    signal,
  });
  if (!res.ok || !res.body) {
    const detail = await res.text();
    throw new Error(detail || `Explain stream failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      const lines = part.split("\n");
      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const payload = line.slice(6);
        if (payload === "[DONE]") return;
        onChunk(payload.replace(/\\n/g, "\n"));
      }
    }
  }
}

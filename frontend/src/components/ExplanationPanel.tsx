"use client";

type Props = {
  text: string;
  streaming: boolean;
  error: string | null;
  onExplain: () => void;
  disabled?: boolean;
};

export function ExplanationPanel({
  text,
  streaming,
  error,
  onExplain,
  disabled,
}: Props) {
  return (
    <section className="flex h-full flex-col border border-ink-700/70 bg-ink-900/50 p-5 shadow-panel">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="font-display text-2xl tracking-tight text-ink-100">
            Window narrative
          </h2>
          <p className="mt-1 text-sm text-ink-500">
            Grounded in the filtered series only. Descriptive — never trading advice.
          </p>
        </div>
        <button
          type="button"
          onClick={onExplain}
          disabled={disabled || streaming}
          className="shrink-0 rounded-sm border border-mint-400/40 px-3 py-2 text-sm font-medium text-mint-400 transition hover:bg-mint-400/10 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {streaming ? "Streaming…" : "Explain window"}
        </button>
      </div>

      <div className="mt-4 min-h-[180px] flex-1 border-t border-ink-700/60 pt-4">
        {error ? (
          <p className="text-sm text-coral-400">{error}</p>
        ) : text ? (
          <p className="whitespace-pre-wrap text-[15px] leading-7 text-ink-300">
            {text}
            {streaming ? (
              <span className="ml-1 inline-block h-4 w-[2px] animate-pulse bg-gold-400 align-middle" />
            ) : null}
          </p>
        ) : (
          <p className="text-sm text-ink-500">
            Apply a date window, then stream a narration of the visible closes.
          </p>
        )}
      </div>
    </section>
  );
}

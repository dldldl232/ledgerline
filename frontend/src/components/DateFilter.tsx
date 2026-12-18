"use client";

type Props = {
  start: string;
  end: string;
  onStartChange: (value: string) => void;
  onEndChange: (value: string) => void;
  onApply: () => void;
  disabled?: boolean;
};

export function DateFilter({
  start,
  end,
  onStartChange,
  onEndChange,
  onApply,
  disabled,
}: Props) {
  return (
    <form
      className="flex flex-wrap items-end gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        onApply();
      }}
    >
      <label className="flex min-w-[140px] flex-col gap-1 text-xs uppercase tracking-[0.14em] text-ink-500">
        From
        <input
          type="date"
          value={start}
          onChange={(e) => onStartChange(e.target.value)}
          className="rounded-sm border border-ink-700 bg-ink-950/70 px-3 py-2 font-mono text-sm text-ink-100 outline-none ring-gold-400/40 focus:ring-2"
          disabled={disabled}
        />
      </label>
      <label className="flex min-w-[140px] flex-col gap-1 text-xs uppercase tracking-[0.14em] text-ink-500">
        To
        <input
          type="date"
          value={end}
          onChange={(e) => onEndChange(e.target.value)}
          className="rounded-sm border border-ink-700 bg-ink-950/70 px-3 py-2 font-mono text-sm text-ink-100 outline-none ring-gold-400/40 focus:ring-2"
          disabled={disabled}
        />
      </label>
      <button
        type="submit"
        disabled={disabled}
        className="rounded-sm bg-gold-400 px-4 py-2 text-sm font-semibold text-ink-950 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
      >
        Apply window
      </button>
    </form>
  );
}

"""Streaming narrative grounded in the filtered price window."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.schemas import PricePointOut, SeriesStats
from app.services.limits import consume_openai_request

SYSTEM_PROMPT = (
    "You are a descriptive market data narrator for Ledgerline. "
    "Explain only the statistics and price points provided in the user message. "
    "Be factual and concise. "
    "Do NOT give trading recommendations, buy/sell advice, price targets, "
    "investment opinions, or suggestions about what anyone should do with money. "
    "If asked for advice, refuse and restate that you only describe the displayed series."
)


def _fmt_money(value: float | None) -> str:
    if value is None:
        return "n/a"
    if value < 0:
        return f"-${abs(value):,.2f}"
    return f"${value:,.2f}"


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    sign = "+" if value >= 0 else ""
    return f"{sign}{value:.2f}%"


def build_user_prompt(stats: SeriesStats, sample_points: list[PricePointOut]) -> str:
    sample_lines = [
        f"- {p.date.isoformat()}: {_fmt_money(p.price)}" for p in sample_points
    ]
    sample_block = "\n".join(sample_lines) if sample_lines else "- (no points)"
    return (
        f"Describe the displayed {stats.symbol} series.\n"
        f"Window: {stats.start} → {stats.end}\n"
        f"Points: {stats.count}\n"
        f"Open (first): {_fmt_money(stats.first_price)}\n"
        f"Close (last): {_fmt_money(stats.last_price)}\n"
        f"Low: {_fmt_money(stats.min_price)}\n"
        f"High: {_fmt_money(stats.max_price)}\n"
        f"Absolute change: {_fmt_money(stats.change_abs)}\n"
        f"Percent change: {_fmt_pct(stats.change_pct)}\n"
        f"Sample points:\n{sample_block}\n"
        "Write 2–4 short paragraphs of descriptive narration only."
    )


def sample_points(points: list[PricePointOut], limit: int = 12) -> list[PricePointOut]:
    if len(points) <= limit:
        return points
    if limit <= 2:
        return [points[0], points[-1]][:limit]
    step = (len(points) - 1) / (limit - 1)
    indexes = sorted({round(i * step) for i in range(limit)})
    return [points[i] for i in indexes]


def build_fallback_narrative(stats: SeriesStats, points: list[PricePointOut]) -> str:
    if stats.count == 0:
        return (
            f"No {stats.symbol} prices are available for the selected date range. "
            "Adjust the filter or import historical data, then try again."
        )

    sample = sample_points(points, limit=8)
    sample_text = "; ".join(f"{p.date.isoformat()} at {_fmt_money(p.price)}" for p in sample)
    direction = "higher" if (stats.change_abs or 0) >= 0 else "lower"
    return (
        f"Over the selected window from {stats.start} to {stats.end}, "
        f"{stats.symbol} has {stats.count} daily closes in view. "
        f"The series opens at {_fmt_money(stats.first_price)} and ends at "
        f"{_fmt_money(stats.last_price)}, finishing {direction} by "
        f"{_fmt_money(stats.change_abs)} ({_fmt_pct(stats.change_pct)}).\n\n"
        f"Within this window the low is {_fmt_money(stats.min_price)} and the high is "
        f"{_fmt_money(stats.max_price)}. "
        "These figures describe only the currently filtered chart data.\n\n"
        f"Representative closes include: {sample_text}. "
        "This narration is descriptive only and does not provide trading advice."
    )


async def stream_text_chunks(
    text: str, chunk_size: int = 28, delay_s: float = 0.02
) -> AsyncIterator[str]:
    import asyncio

    for i in range(0, len(text), chunk_size):
        yield text[i : i + chunk_size]
        if delay_s > 0:
            await asyncio.sleep(delay_s)


class OpenAIUnavailableError(RuntimeError):
    """Raised when upstream OpenAI is required but fallback would be used."""


def explanation_source(settings: Settings | None = None) -> str:
    """Return 'openai' when OPENAI_API_KEY is configured, else 'fallback'."""
    cfg = settings or get_settings()
    return "openai" if cfg.openai_api_key else "fallback"


def build_openai_payload(
    *,
    stats: SeriesStats,
    points: list[PricePointOut],
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Build the Chat Completions body. System prompt stays descriptive-only."""
    cfg = settings or get_settings()
    return {
        "model": cfg.openai_model,
        "stream": True,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": build_user_prompt(stats, sample_points(points)),
            },
        ],
        "temperature": 0.3,
    }


async def stream_openai_explanation(
    *,
    stats: SeriesStats,
    points: list[PricePointOut],
    settings: Settings | None = None,
    require_openai: bool = False,
    source_out: list[str] | None = None,
) -> AsyncIterator[str]:
    """Stream explanation chunks from OpenAI when OPENAI_API_KEY is set.

    Env var: OPENAI_API_KEY (required for live model streaming).
    Optional: OPENAI_MODEL (default gpt-4o-mini).
    Without a key (or on upstream errors), streams a deterministic fallback
    unless ``require_openai=True``, which raises ``OpenAIUnavailableError``.

    When ``source_out`` is provided, appends the actual source used:
    ``\"openai\"`` or ``\"fallback\"``.
    """
    cfg = settings or get_settings()

    def _record(source: str) -> None:
        if source_out is not None:
            source_out.clear()
            source_out.append(source)

    async def _fallback(reason: str) -> AsyncIterator[str]:
        if require_openai:
            raise OpenAIUnavailableError(
                f"Upstream OpenAI required but fallback would be used: {reason}"
            )
        _record("fallback")
        async for chunk in stream_text_chunks(build_fallback_narrative(stats, points)):
            yield chunk

    if not cfg.openai_api_key:
        async for chunk in _fallback("OPENAI_API_KEY is not set"):
            yield chunk
        return

    budget = consume_openai_request(settings=cfg)
    if not budget.allowed:
        async for chunk in _fallback(
            "OpenAI request budget exhausted "
            f"(day/month limits; retry after ~{budget.retry_after}s)"
        ):
            yield chunk
        return

    payload = build_openai_payload(stats=stats, points=points, settings=cfg)

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            async with client.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {cfg.openai_api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread())[:200].decode("utf-8", errors="replace")
                    async for chunk in _fallback(
                        f"HTTP {response.status_code}: {body}"
                    ):
                        yield chunk
                    return

                _record("openai")
                async for line in response.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    delta = (
                        event.get("choices", [{}])[0]
                        .get("delta", {})
                        .get("content")
                    )
                    if delta:
                        yield delta
    except OpenAIUnavailableError:
        raise
    except httpx.HTTPError as exc:
        async for chunk in _fallback(f"transport error: {exc}"):
            yield chunk

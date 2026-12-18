#!/usr/bin/env python3
"""Live OpenAI SSE verify for Ledgerline explain stream.

Requires OPENAI_API_KEY in the environment. Never prints the key.
Streams a short descriptive narration for a fixed date window and writes a
redacted snippet to stdout / optional --out path.

A successful run REQUIRES upstream OpenAI (source=openai). Deterministic
fallback counts as failure even when a key is present but the API errors.

Usage:
  cd backend
  PYTHONPATH=. python scripts/verify_openai_stream.py
  PYTHONPATH=. python scripts/verify_openai_stream.py --out /tmp/openai-snippet.txt
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import date
from pathlib import Path

# Ensure backend root is on path when run as a script
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings, get_settings  # noqa: E402
from app.schemas import PricePointOut, SeriesStats  # noqa: E402
from app.services.explain import (  # noqa: E402
    SYSTEM_PROMPT,
    OpenAIUnavailableError,
    stream_openai_explanation,
)


def _window_fixture() -> tuple[SeriesStats, list[PricePointOut]]:
    points = [
        PricePointOut(date=date(2024, 1, 1), price=42000.0, symbol="BTC-USD"),
        PricePointOut(date=date(2024, 1, 15), price=43500.0, symbol="BTC-USD"),
        PricePointOut(date=date(2024, 1, 31), price=44800.0, symbol="BTC-USD"),
        PricePointOut(date=date(2024, 2, 15), price=51000.0, symbol="BTC-USD"),
        PricePointOut(date=date(2024, 2, 29), price=61000.0, symbol="BTC-USD"),
    ]
    stats = SeriesStats(
        symbol="BTC-USD",
        count=len(points),
        start=points[0].date,
        end=points[-1].date,
        first_price=points[0].price,
        last_price=points[-1].price,
        min_price=min(p.price for p in points),
        max_price=max(p.price for p in points),
        change_abs=points[-1].price - points[0].price,
        change_pct=((points[-1].price - points[0].price) / points[0].price) * 100.0,
    )
    return stats, points


async def run_verify() -> tuple[str, str]:
    """Return (source, text). Fails unless source is openai."""
    get_settings.cache_clear()
    settings = Settings()
    if not settings.openai_api_key:
        raise SystemExit(
            "BLOCKER: OPENAI_API_KEY is not set. "
            "Export OPENAI_API_KEY (and optional OPENAI_MODEL) then re-run. "
            "Cloud Agents: add the secret under the environment or Apps > App Secrets."
        )

    if "trading advice" not in SYSTEM_PROMPT.lower() and "buy/sell" not in SYSTEM_PROMPT.lower():
        raise SystemExit("SYSTEM_PROMPT missing trading-advice prohibition")

    stats, points = _window_fixture()
    source_out: list[str] = []
    chunks: list[str] = []
    try:
        async for chunk in stream_openai_explanation(
            stats=stats,
            points=points,
            settings=settings,
            require_openai=True,
            source_out=source_out,
        ):
            chunks.append(chunk)
            print(chunk, end="", flush=True)
    except OpenAIUnavailableError as exc:
        raise SystemExit(
            f"FAIL: verify requires upstream OpenAI; fallback used instead ({exc})"
        ) from exc
    print()

    source = source_out[0] if source_out else "unknown"
    if source != "openai":
        raise SystemExit(
            f"FAIL: expected X-Explanation-Source equivalent source=openai, got {source!r}. "
            "Deterministic fallback is not a successful verify."
        )

    text = "".join(chunks).strip()
    if len(text) < 40:
        raise SystemExit(f"Unexpected short response ({len(text)} chars)")
    return source, text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        help="Write redacted snippet (no secrets) to this path",
    )
    args = parser.parse_args()

    source, text = asyncio.run(run_verify())
    snippet = text[:400] + ("…" if len(text) > 400 else "")
    key_present = bool(os.environ.get("OPENAI_API_KEY"))
    report = (
        f"source={source}\n"
        f"window=2024-01-01→2024-02-29\n"
        f"model={os.environ.get('OPENAI_MODEL', 'gpt-4o-mini')}\n"
        f"OPENAI_API_KEY_set={key_present}\n"
        f"chars={len(text)}\n"
        f"snippet:\n{snippet}\n"
    )
    print("--- verify summary (no secrets) ---", file=sys.stderr)
    print(report, file=sys.stderr)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
        print(f"Wrote {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()

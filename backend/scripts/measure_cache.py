#!/usr/bin/env python3
"""Measure cached vs uncached date-range price query latency.

Uses an in-process SQLite DB + FakeRedis so numbers are reproducible in CI
without external services. Reports mean latency over N iterations.

Usage:
  cd backend
  PYTHONPATH=. python scripts/measure_cache.py
"""

from __future__ import annotations

import statistics
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import fakeredis
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import PricePoint
from app.services.cache import invalidate_price_cache
from app.services.prices import query_prices


def _seed(session, days: int = 365) -> None:
    start = date(2024, 1, 1)
    rows = [
        PricePoint(
            symbol="BTC-USD",
            price_date=start + timedelta(days=i),
            close_price=40_000 + i * 17.5,
        )
        for i in range(days)
    ]
    session.add_all(rows)
    session.commit()


def _timed(fn, n: int) -> list[float]:
    samples: list[float] = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return samples


def main() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    redis = fakeredis.FakeRedis(decode_responses=True)
    _seed(db, days=365)

    start, end = date(2024, 3, 1), date(2024, 8, 31)
    iterations = 50

    def uncached():
        return query_prices(
            db, symbol="BTC-USD", start=start, end=end, use_cache=False
        )

    # Warm / populate cache once
    query_prices(
        db, symbol="BTC-USD", start=start, end=end, use_cache=True, redis_client=redis
    )

    def cached():
        return query_prices(
            db,
            symbol="BTC-USD",
            start=start,
            end=end,
            use_cache=True,
            redis_client=redis,
        )

    uncached_ms = _timed(uncached, iterations)
    cached_ms = _timed(cached, iterations)

    invalidate_price_cache(symbol="BTC-USD", client=redis)
    after_invalidate = query_prices(
        db, symbol="BTC-USD", start=start, end=end, use_cache=True, redis_client=redis
    )

    report = {
        "iterations": iterations,
        "window": f"{start.isoformat()}→{end.isoformat()}",
        "points": after_invalidate.count,
        "uncached_mean_ms": round(statistics.mean(uncached_ms), 3),
        "uncached_p50_ms": round(statistics.median(uncached_ms), 3),
        "cached_mean_ms": round(statistics.mean(cached_ms), 3),
        "cached_p50_ms": round(statistics.median(cached_ms), 3),
        "speedup_mean": round(
            statistics.mean(uncached_ms) / max(statistics.mean(cached_ms), 1e-9), 2
        ),
        "note": "In-process SQLite + FakeRedis microbench (not production RTT)",
    }
    for k, v in report.items():
        print(f"{k}={v}")
    return


if __name__ == "__main__":
    main()

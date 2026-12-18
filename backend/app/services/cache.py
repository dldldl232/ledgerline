"""Redis cache for date-range price queries with import invalidation."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import redis

from app.config import Settings, get_settings
from app.schemas import PriceSeriesResponse
from app.services.redis_client import redis_from_settings

logger = logging.getLogger(__name__)

PRICES_PREFIX = "ledgerline:prices:"


def prices_cache_key(
    symbol: str,
    start: date | None,
    end: date | None,
) -> str:
    start_s = start.isoformat() if start else "*"
    end_s = end.isoformat() if end else "*"
    return f"{PRICES_PREFIX}{symbol}:{start_s}:{end_s}"


def get_cached_prices(
    *,
    symbol: str,
    start: date | None,
    end: date | None,
    client: redis.Redis | None = None,
    settings: Settings | None = None,
) -> PriceSeriesResponse | None:
    cfg = settings or get_settings()
    r = client or redis_from_settings(cfg)
    key = prices_cache_key(symbol, start, end)
    try:
        raw = r.get(key)
    except redis.RedisError as exc:
        logger.warning("Redis get failed for %s: %s", key, exc)
        return None
    if not raw:
        return None
    try:
        return PriceSeriesResponse.model_validate_json(raw)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Invalid cache payload for %s: %s", key, exc)
        return None


def set_cached_prices(
    series: PriceSeriesResponse,
    *,
    start: date | None,
    end: date | None,
    client: redis.Redis | None = None,
    settings: Settings | None = None,
) -> None:
    cfg = settings or get_settings()
    r = client or redis_from_settings(cfg)
    key = prices_cache_key(series.symbol, start, end)
    try:
        r.setex(key, cfg.cache_ttl_seconds, series.model_dump_json())
    except redis.RedisError as exc:
        logger.warning("Redis set failed for %s: %s", key, exc)


def invalidate_price_cache(
    *,
    symbol: str | None = None,
    client: redis.Redis | None = None,
    settings: Settings | None = None,
) -> int:
    """Delete cached price queries. Returns number of keys removed."""
    cfg = settings or get_settings()
    r = client or redis_from_settings(cfg)
    symbol = symbol or cfg.asset_symbol
    pattern = f"{PRICES_PREFIX}{symbol}:*"
    deleted = 0
    try:
        for key in r.scan_iter(match=pattern, count=200):
            deleted += int(r.delete(key))
    except redis.RedisError as exc:
        logger.warning("Redis invalidate failed for %s: %s", pattern, exc)
        return 0
    return deleted


def cache_stats_payload(hit: bool, **extra: Any) -> dict[str, Any]:
    return {"cache": "hit" if hit else "miss", **extra}

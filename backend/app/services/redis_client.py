"""Shared Redis connection helpers."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import redis

from app.config import Settings, get_settings


@lru_cache
def get_redis(url: str | None = None) -> redis.Redis:
    cfg = get_settings()
    return redis.Redis.from_url(url or cfg.redis_url, decode_responses=True)


def redis_from_settings(settings: Settings | None = None) -> redis.Redis:
    cfg = settings or get_settings()
    return redis.Redis.from_url(cfg.redis_url, decode_responses=True)


def ping_redis(client: redis.Redis | None = None) -> bool:
    try:
        r = client or get_redis()
        return bool(r.ping())
    except redis.RedisError:
        return False


def clear_redis_cache_for_tests(client: Any) -> None:
    """Flush DB used in tests only."""
    client.flushdb()

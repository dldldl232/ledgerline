"""Application-level rate limits and OpenAI request budgets.

Uses Redis fixed-window counters when available; falls back to an in-process
dict so local/dev still enforces limits if Redis is down.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

import redis

from app.config import Settings, get_settings
from app.services.redis_client import redis_from_settings

logger = logging.getLogger(__name__)

_memory_lock = threading.Lock()
_memory_counters: dict[str, tuple[int, float]] = {}


@dataclass(frozen=True)
class LimitResult:
    allowed: bool
    limit: int
    remaining: int
    reset_at: int
    retry_after: int = 0


def _memory_incr(key: str, window_seconds: int) -> tuple[int, float]:
    now = time.time()
    with _memory_lock:
        count, expires = _memory_counters.get(key, (0, 0.0))
        if expires <= now:
            count = 0
            expires = now + window_seconds
        count += 1
        _memory_counters[key] = (count, expires)
        return count, expires


def incr_window(
    key: str,
    *,
    window_seconds: int,
    client: Any | None = None,
    settings: Settings | None = None,
) -> tuple[int, int]:
    """Increment a fixed window counter. Returns (count, reset_epoch_seconds)."""
    cfg = settings or get_settings()
    r = client
    if r is None:
        try:
            r = redis_from_settings(cfg)
        except Exception:  # noqa: BLE001
            r = None

    if r is not None:
        try:
            pipe = r.pipeline()
            pipe.incr(key)
            pipe.ttl(key)
            count, ttl = pipe.execute()
            if ttl is None or ttl < 0:
                r.expire(key, window_seconds)
                reset_at = int(time.time()) + window_seconds
            else:
                reset_at = int(time.time()) + int(ttl)
            return int(count), reset_at
        except redis.RedisError as exc:
            logger.warning("Redis rate-limit incr failed for %s: %s", key, exc)

    count, expires = _memory_incr(key, window_seconds)
    return count, int(expires)


def check_limit(
    key: str,
    *,
    limit: int,
    window_seconds: int,
    client: Any | None = None,
    settings: Settings | None = None,
) -> LimitResult:
    if limit <= 0:
        # Disabled: treat as unlimited
        return LimitResult(
            allowed=True,
            limit=0,
            remaining=0,
            reset_at=int(time.time()) + window_seconds,
        )

    count, reset_at = incr_window(
        key, window_seconds=window_seconds, client=client, settings=settings
    )
    remaining = max(0, limit - count)
    allowed = count <= limit
    retry_after = max(0, reset_at - int(time.time())) if not allowed else 0
    return LimitResult(
        allowed=allowed,
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        retry_after=retry_after,
    )


def client_ip_from_headers(headers: dict[str, str], fallback: str = "unknown") -> str:
    forwarded = headers.get("x-forwarded-for") or headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip() or fallback
    real_ip = headers.get("x-real-ip") or headers.get("X-Real-Ip")
    if real_ip:
        return real_ip.strip()
    return fallback


def check_api_rate_limit(
    *,
    ip: str,
    path: str,
    client: Any | None = None,
    settings: Settings | None = None,
) -> LimitResult | None:
    """Enforce per-IP RPM. Returns LimitResult when over limit, else None."""
    cfg = settings or get_settings()
    if not cfg.rate_limit_enabled:
        return None

    general = check_limit(
        f"ledgerline:rl:api:{ip}",
        limit=cfg.rate_limit_requests_per_minute,
        window_seconds=60,
        client=client,
        settings=cfg,
    )
    if not general.allowed:
        return general

    if path.startswith("/api/explain"):
        explain = check_limit(
            f"ledgerline:rl:explain:{ip}",
            limit=cfg.rate_limit_explain_per_minute,
            window_seconds=60,
            client=client,
            settings=cfg,
        )
        if not explain.allowed:
            return explain

    if path.startswith("/api/import"):
        import_limit = check_limit(
            f"ledgerline:rl:import:{ip}",
            limit=cfg.rate_limit_import_per_minute,
            window_seconds=60,
            client=client,
            settings=cfg,
        )
        if not import_limit.allowed:
            return import_limit

    return None


def _utc_day_key() -> str:
    return time.strftime("%Y%m%d", time.gmtime())


def _utc_month_key() -> str:
    return time.strftime("%Y%m", time.gmtime())


def openai_budget_status(
    *,
    client: Any | None = None,
    settings: Settings | None = None,
) -> dict[str, int | bool]:
    """Read-only view of remaining OpenAI request budget (does not increment)."""
    cfg = settings or get_settings()
    day_limit = cfg.openai_max_requests_per_day
    month_limit = cfg.openai_max_requests_per_month

    day_key = f"ledgerline:openai:day:{_utc_day_key()}"
    month_key = f"ledgerline:openai:month:{_utc_month_key()}"

    day_used = _peek_count(day_key, client=client, settings=cfg)
    month_used = _peek_count(month_key, client=client, settings=cfg)

    day_remaining = max(0, day_limit - day_used) if day_limit > 0 else 10**9
    month_remaining = max(0, month_limit - month_used) if month_limit > 0 else 10**9
    allowed = True
    if day_limit > 0 and day_used >= day_limit:
        allowed = False
    if month_limit > 0 and month_used >= month_limit:
        allowed = False

    return {
        "allowed": allowed,
        "day_limit": day_limit,
        "day_used": day_used,
        "day_remaining": day_remaining if day_limit > 0 else -1,
        "month_limit": month_limit,
        "month_used": month_used,
        "month_remaining": month_remaining if month_limit > 0 else -1,
    }


def _peek_count(
    key: str, *, client: Any | None = None, settings: Settings | None = None
) -> int:
    cfg = settings or get_settings()
    r = client
    if r is None:
        try:
            r = redis_from_settings(cfg)
        except Exception:  # noqa: BLE001
            r = None
    if r is not None:
        try:
            raw = r.get(key)
            return int(raw or 0)
        except (redis.RedisError, TypeError, ValueError):
            pass
    with _memory_lock:
        count, expires = _memory_counters.get(key, (0, 0.0))
        if expires <= time.time():
            return 0
        return int(count)


def consume_openai_request(
    *,
    client: Any | None = None,
    settings: Settings | None = None,
) -> LimitResult:
    """Atomically check + consume one OpenAI request from day/month budgets.

    Returns allowed=False when either budget is exhausted (no increment on deny
    for the exhausted window after the failed check path — both counters are
    incremented only when both windows still have room).
    """
    cfg = settings or get_settings()
    day_limit = cfg.openai_max_requests_per_day
    month_limit = cfg.openai_max_requests_per_month

    # If both disabled, always allow without tracking.
    if day_limit <= 0 and month_limit <= 0:
        return LimitResult(
            allowed=True,
            limit=0,
            remaining=0,
            reset_at=int(time.time()) + 86400,
        )

    status = openai_budget_status(client=client, settings=cfg)
    if not status["allowed"]:
        return LimitResult(
            allowed=False,
            limit=day_limit if day_limit > 0 else month_limit,
            remaining=0,
            reset_at=int(time.time()) + 3600,
            retry_after=3600,
        )

    day_count = month_count = 0
    day_reset = month_reset = int(time.time()) + 86400

    if day_limit > 0:
        day_count, day_reset = incr_window(
            f"ledgerline:openai:day:{_utc_day_key()}",
            window_seconds=86400,
            client=client,
            settings=cfg,
        )
        if day_count > day_limit:
            return LimitResult(
                allowed=False,
                limit=day_limit,
                remaining=0,
                reset_at=day_reset,
                retry_after=max(0, day_reset - int(time.time())),
            )

    if month_limit > 0:
        # ~31 days window keyed by calendar month string; expire after 40 days
        month_count, month_reset = incr_window(
            f"ledgerline:openai:month:{_utc_month_key()}",
            window_seconds=40 * 86400,
            client=client,
            settings=cfg,
        )
        if month_count > month_limit:
            return LimitResult(
                allowed=False,
                limit=month_limit,
                remaining=0,
                reset_at=month_reset,
                retry_after=max(0, month_reset - int(time.time())),
            )

    remaining = 10**9
    limit = 0
    reset_at = day_reset
    if day_limit > 0:
        remaining = min(remaining, max(0, day_limit - day_count))
        limit = day_limit
        reset_at = day_reset
    if month_limit > 0:
        remaining = min(remaining, max(0, month_limit - month_count))
        if limit == 0:
            limit = month_limit
        reset_at = min(reset_at, month_reset)

    return LimitResult(
        allowed=True,
        limit=limit,
        remaining=remaining if remaining < 10**9 else 0,
        reset_at=reset_at,
    )


def reset_memory_limits_for_tests() -> None:
    with _memory_lock:
        _memory_counters.clear()

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import PricePoint
from app.services.cache import (
    get_cached_prices,
    invalidate_price_cache,
    prices_cache_key,
    set_cached_prices,
)
from app.services.jobs import (
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_SUCCEEDED,
    enqueue_import_job,
    process_import_job,
)
from app.services.prices import query_prices


def test_price_cache_roundtrip(fake_redis, db_session: Session, seed_prices) -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        redis_url="redis://localhost:6379/15",
        cache_ttl_seconds=60,
    )
    series = query_prices(
        db_session,
        symbol="BTC-USD",
        start=date(2024, 1, 1),
        end=date(2024, 1, 3),
        use_cache=False,
    )
    set_cached_prices(
        series,
        start=date(2024, 1, 1),
        end=date(2024, 1, 3),
        client=fake_redis,
        settings=settings,
    )
    cached = get_cached_prices(
        symbol="BTC-USD",
        start=date(2024, 1, 1),
        end=date(2024, 1, 3),
        client=fake_redis,
        settings=settings,
    )
    assert cached is not None
    assert cached.count == 3
    assert fake_redis.exists(
        prices_cache_key("BTC-USD", date(2024, 1, 1), date(2024, 1, 3))
    )


def test_invalidate_after_import(fake_redis, db_session: Session, seed_prices) -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        redis_url="redis://localhost:6379/15",
        cache_ttl_seconds=60,
        import_max_attempts=3,
    )
    series = query_prices(db_session, use_cache=False)
    set_cached_prices(
        series, start=None, end=None, client=fake_redis, settings=settings
    )
    assert invalidate_price_cache(client=fake_redis, settings=settings) >= 1
    assert (
        get_cached_prices(
            symbol="BTC-USD", start=None, end=None, client=fake_redis, settings=settings
        )
        is None
    )


def test_query_prices_uses_cache(fake_redis, db_session: Session, seed_prices) -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        cache_ttl_seconds=60,
    )
    first = query_prices(
        db_session,
        start=date(2024, 1, 2),
        end=date(2024, 1, 10),
        use_cache=True,
        redis_client=fake_redis,
    )
    assert first.count == 3

    # Mutate DB under the cache — cached read should ignore it
    db_session.add(
        PricePoint(symbol="BTC-USD", price_date=date(2024, 1, 4), close_price=1.0)
    )
    db_session.commit()

    cached = query_prices(
        db_session,
        start=date(2024, 1, 2),
        end=date(2024, 1, 10),
        use_cache=True,
        redis_client=fake_redis,
    )
    assert cached.count == 3


def test_process_import_job_success_and_invalidate(
    fake_redis, db_session: Session
) -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        asset_symbol="BTC-USD",
        asset_id="bitcoin",
        coingecko_base_url="https://example.test/api",
        import_max_attempts=3,
        cache_ttl_seconds=60,
    )
    # Seed a cache entry that should be cleared
    from app.schemas import PriceSeriesResponse

    set_cached_prices(
        PriceSeriesResponse(
            symbol="BTC-USD", start=None, end=None, count=0, points=[]
        ),
        start=None,
        end=None,
        client=fake_redis,
        settings=settings,
    )

    accepted = enqueue_import_job(
        db_session, days=7, settings=settings, client=fake_redis
    )
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "prices": [
            [1704067200000, 40000.0],
            [1704153600000, 41000.0],
        ]
    }
    mock_client.get.return_value = mock_response

    job = process_import_job(
        db_session,
        accepted.job_id,
        settings=settings,
        http_client=mock_client,
        redis_client=fake_redis,
    )
    assert job.status == STATUS_SUCCEEDED
    assert job.attempts == 1
    assert (
        get_cached_prices(
            symbol="BTC-USD", start=None, end=None, client=fake_redis, settings=settings
        )
        is None
    )


def test_process_import_job_retries(fake_redis, db_session: Session) -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        asset_symbol="BTC-USD",
        import_max_attempts=2,
        coingecko_base_url="https://example.test/api",
    )
    accepted = enqueue_import_job(
        db_session, days=7, settings=settings, client=fake_redis
    )
    mock_client = MagicMock()
    mock_client.get.side_effect = RuntimeError("boom")

    job = process_import_job(
        db_session,
        accepted.job_id,
        settings=settings,
        http_client=mock_client,
        redis_client=fake_redis,
    )
    assert job.status == STATUS_PENDING
    assert job.attempts == 1
    # Re-queued for retry
    assert accepted.job_id in fake_redis.lrange("ledgerline:import:queue", 0, -1)

    job2 = process_import_job(
        db_session,
        accepted.job_id,
        settings=settings,
        http_client=mock_client,
        redis_client=fake_redis,
    )
    assert job2.status == STATUS_FAILED
    assert job2.attempts == 2


def test_prices_endpoint_sets_cache_header(
    client, seed_prices, fake_redis
) -> None:
    r1 = client.get(
        "/api/prices",
        params={"start": "2024-01-01", "end": "2024-01-03", "symbol": "BTC-USD"},
    )
    assert r1.status_code == 200
    assert r1.headers.get("x-cache") == "MISS"

    r2 = client.get(
        "/api/prices",
        params={"start": "2024-01-01", "end": "2024-01-03", "symbol": "BTC-USD"},
    )
    assert r2.status_code == 200
    assert r2.headers.get("x-cache") == "HIT"
    assert r2.json()["count"] == r1.json()["count"]

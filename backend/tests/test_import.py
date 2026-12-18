from __future__ import annotations

from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import PricePoint
from app.services.import_prices import (
    count_prices,
    fetch_coingecko_market_chart,
    import_historical_prices,
    upsert_price_points,
)
from app.services.prices import query_prices


def test_fetch_coingecko_market_chart_parses_daily_closes() -> None:
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {
        "prices": [
            [1704067200000, 42000.5],  # 2024-01-01 UTC
            [1704153600000, 43010.25],  # 2024-01-02 UTC
            [1704153600000 + 1, 43011.0],  # same day → last wins
        ]
    }
    mock_client.get.return_value = mock_response

    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        coingecko_base_url="https://example.test/api",
        asset_id="bitcoin",
        asset_symbol="BTC-USD",
    )
    points = fetch_coingecko_market_chart(
        days=30, settings=settings, client=mock_client
    )

    assert points == [
        (date(2024, 1, 1), 42000.5),
        (date(2024, 1, 2), 43011.0),
    ]
    mock_client.get.assert_called_once()


def test_upsert_and_import_roundtrip(db_session: Session) -> None:
    written = upsert_price_points(
        db_session,
        [
            (date(2024, 2, 1), 50000.0),
            (date(2024, 2, 2), 51000.0),
        ],
        symbol="BTC-USD",
    )
    assert written == 2

    # Update existing + insert new
    written_again = upsert_price_points(
        db_session,
        [
            (date(2024, 2, 1), 50500.0),
            (date(2024, 2, 3), 52000.0),
        ],
        symbol="BTC-USD",
    )
    assert written_again == 2

    series = query_prices(db_session, symbol="BTC-USD")
    assert series.count == 3
    assert series.points[0].price == 50500.0
    assert series.points[-1].price == 52000.0


def test_import_historical_prices_uses_client(db_session: Session) -> None:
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
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        asset_symbol="BTC-USD",
        asset_id="bitcoin",
        coingecko_base_url="https://example.test/api",
    )

    result = import_historical_prices(
        db_session, days=7, settings=settings, client=mock_client
    )
    assert result.fetched == 2
    assert result.upserted == 2
    assert result.symbol == "BTC-USD"
    assert result.start == date(2024, 1, 1)


def test_failed_import_rolls_back_partial_writes(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: mid-import failure must leave the DB clean (no partial rows)."""
    import app.services.import_prices as import_mod

    monkeypatch.setattr(import_mod, "UPSERT_CHUNK_SIZE", 10)

    upsert_price_points(
        db_session,
        [(date(2023, 6, 1), 25000.0)],
        symbol="BTC-USD",
    )
    baseline = count_prices(db_session, "BTC-USD")
    assert baseline == 1

    # Enough points for ≥2 upsert chunks at chunk_size=10.
    prices_payload = []
    for day in range(1, 26):
        ts = datetime(2024, 1, day, tzinfo=timezone.utc).timestamp() * 1000
        prices_payload.append([int(ts), 40000.0 + day])

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = {"prices": prices_payload}
    mock_client.get.return_value = mock_response
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        asset_symbol="BTC-USD",
        asset_id="bitcoin",
        coingecko_base_url="https://example.test/api",
    )

    flush_calls = {"n": 0}
    original_flush = db_session.flush

    def flush_then_fail(*args, **kwargs):
        flush_calls["n"] += 1
        original_flush(*args, **kwargs)
        if flush_calls["n"] >= 2:
            raise RuntimeError("simulated mid-import failure")

    monkeypatch.setattr(db_session, "flush", flush_then_fail)
    with pytest.raises(RuntimeError, match="simulated mid-import failure"):
        import_historical_prices(
            db_session,
            days=30,
            settings=settings,
            client=mock_client,
        )

    # After rollback, only the baseline row remains — no partial 2024 dirty data.
    assert flush_calls["n"] >= 2
    assert count_prices(db_session, "BTC-USD") == baseline
    remaining = list(
        db_session.scalars(select(PricePoint).where(PricePoint.symbol == "BTC-USD")).all()
    )
    assert len(remaining) == 1
    assert remaining[0].price_date == date(2023, 6, 1)
    assert remaining[0].close_price == 25000.0
    assert all(row.price_date.year != 2024 for row in remaining)

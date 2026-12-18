"""Import historical BTC-USD prices from CoinGecko into PostgreSQL."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import PricePoint
from app.schemas import ImportResult

# Chunk size for upserts within a single transaction (enables mid-import failure tests).
UPSERT_CHUNK_SIZE = 50


def _ms_to_date(ms: int) -> date:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date()


def fetch_coingecko_market_chart(
    *,
    days: int = 365,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> list[tuple[date, float]]:
    """Fetch daily close prices from CoinGecko market_chart endpoint."""
    cfg = settings or get_settings()
    url = f"{cfg.coingecko_base_url}/coins/{cfg.asset_id}/market_chart"
    params = {"vs_currency": "usd", "days": str(days), "interval": "daily"}

    owns_client = client is None
    http = client or httpx.Client(timeout=30.0)
    try:
        response = http.get(url, params=params)
        response.raise_for_status()
        payload: dict[str, Any] = response.json()
    finally:
        if owns_client:
            http.close()

    prices = payload.get("prices") or []
    by_day: dict[date, float] = {}
    for item in prices:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        ts_ms, price = item[0], item[1]
        by_day[_ms_to_date(int(ts_ms))] = float(price)

    return sorted(by_day.items(), key=lambda row: row[0])


def _dialect_insert(db: Session):
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as dialect_insert
    else:
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    return dialect, dialect_insert


def upsert_price_points(
    db: Session,
    points: list[tuple[date, float]],
    *,
    symbol: str | None = None,
    source: str = "coingecko",
    commit: bool = True,
    chunk_size: int | None = None,
) -> int:
    """Insert or update price rows inside one transaction.

    When ``commit`` is True (default), commits on success and rolls back on
    failure so a mid-import error leaves no partial dirty rows.
    When ``commit`` is False, flushes only — caller owns commit/rollback.
    """
    if not points:
        return 0

    size = max(1, chunk_size if chunk_size is not None else UPSERT_CHUNK_SIZE)
    cfg = get_settings()
    symbol = symbol or cfg.asset_symbol
    rows = [
        {
            "symbol": symbol,
            "price_date": price_date,
            "close_price": close_price,
            "source": source,
        }
        for price_date, close_price in points
    ]

    dialect, dialect_insert = _dialect_insert(db)
    written = 0
    try:
        for i in range(0, len(rows), size):
            chunk = rows[i : i + size]
            stmt = dialect_insert(PricePoint).values(chunk)
            if dialect == "sqlite":
                stmt = stmt.on_conflict_do_update(
                    index_elements=["symbol", "price_date"],
                    set_={
                        "close_price": stmt.excluded.close_price,
                        "source": stmt.excluded.source,
                    },
                )
            else:
                stmt = stmt.on_conflict_do_update(
                    constraint="uq_symbol_price_date",
                    set_={
                        "close_price": stmt.excluded.close_price,
                        "source": stmt.excluded.source,
                    },
                )
            result = db.execute(stmt)
            written += result.rowcount if result.rowcount and result.rowcount > 0 else len(chunk)
            db.flush()
        if commit:
            db.commit()
    except Exception:
        if commit:
            db.rollback()
        raise
    return written


def import_historical_prices(
    db: Session,
    *,
    days: int = 365,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
) -> ImportResult:
    """Fetch + upsert in one DB transaction. Failure rolls back all price writes."""
    cfg = settings or get_settings()
    try:
        points = fetch_coingecko_market_chart(days=days, settings=cfg, client=client)
        upserted = upsert_price_points(
            db, points, symbol=cfg.asset_symbol, commit=False
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    dates = [p[0] for p in points]
    return ImportResult(
        symbol=cfg.asset_symbol,
        fetched=len(points),
        upserted=upserted,
        start=min(dates) if dates else None,
        end=max(dates) if dates else None,
    )


def count_prices(db: Session, symbol: str) -> int:
    return len(db.scalars(select(PricePoint).where(PricePoint.symbol == symbol)).all())

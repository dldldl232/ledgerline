"""Query stored price series and compute window stats."""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import PricePoint
from app.schemas import PricePointOut, PriceSeriesResponse, SeriesStats
from app.services.cache import get_cached_prices, set_cached_prices


def query_prices(
    db: Session,
    *,
    symbol: str | None = None,
    start: date | None = None,
    end: date | None = None,
    use_cache: bool = True,
    redis_client=None,
) -> PriceSeriesResponse:
    cfg = get_settings()
    symbol = symbol or cfg.asset_symbol

    if use_cache:
        cached = get_cached_prices(
            symbol=symbol, start=start, end=end, client=redis_client, settings=cfg
        )
        if cached is not None:
            return cached

    stmt = select(PricePoint).where(PricePoint.symbol == symbol)
    if start is not None:
        stmt = stmt.where(PricePoint.price_date >= start)
    if end is not None:
        stmt = stmt.where(PricePoint.price_date <= end)
    stmt = stmt.order_by(PricePoint.price_date.asc())

    rows = list(db.scalars(stmt).all())
    points = [
        PricePointOut(date=row.price_date, price=row.close_price, symbol=row.symbol)
        for row in rows
    ]
    series = PriceSeriesResponse(
        symbol=symbol,
        start=points[0].date if points else None,
        end=points[-1].date if points else None,
        count=len(points),
        points=points,
    )

    if use_cache:
        set_cached_prices(
            series, start=start, end=end, client=redis_client, settings=cfg
        )
    return series


def compute_stats(series: PriceSeriesResponse) -> SeriesStats:
    if not series.points:
        return SeriesStats(
            symbol=series.symbol,
            count=0,
            start=None,
            end=None,
            first_price=None,
            last_price=None,
            min_price=None,
            max_price=None,
            change_abs=None,
            change_pct=None,
        )

    prices = [p.price for p in series.points]
    first = prices[0]
    last = prices[-1]
    change_abs = last - first
    change_pct = (change_abs / first * 100.0) if first else None
    return SeriesStats(
        symbol=series.symbol,
        count=series.count,
        start=series.start,
        end=series.end,
        first_price=first,
        last_price=last,
        min_price=min(prices),
        max_price=max(prices),
        change_abs=change_abs,
        change_pct=change_pct,
    )

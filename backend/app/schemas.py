from datetime import date

from pydantic import BaseModel, Field


class PricePointOut(BaseModel):
    date: date
    price: float
    symbol: str

    model_config = {"from_attributes": True}


class PriceSeriesResponse(BaseModel):
    symbol: str
    start: date | None
    end: date | None
    count: int
    points: list[PricePointOut]


class ImportResult(BaseModel):
    symbol: str
    fetched: int
    upserted: int
    start: date | None
    end: date | None


class SeriesStats(BaseModel):
    symbol: str
    count: int
    start: date | None
    end: date | None
    first_price: float | None
    last_price: float | None
    min_price: float | None
    max_price: float | None
    change_abs: float | None
    change_pct: float | None


class ExplainRequest(BaseModel):
    start: date | None = None
    end: date | None = None
    symbol: str = Field(default="BTC-USD")

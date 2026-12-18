from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, init_db
from app.schemas import ExplainRequest, ImportResult, PriceSeriesResponse, SeriesStats
from app.services.explain import explanation_source, stream_openai_explanation
from app.services.import_prices import import_historical_prices
from app.services.prices import compute_stats, query_prices


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Ledgerline API",
    version="0.1.0",
    lifespan=lifespan,
)

settings = get_settings()
origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/import", response_model=ImportResult)
def trigger_import(
    days: int = Query(default=365, ge=1, le=3650),
    db: Session = Depends(get_db),
) -> ImportResult:
    try:
        return import_historical_prices(db, days=days)
    except Exception as exc:  # noqa: BLE001 — surface import failures cleanly
        raise HTTPException(status_code=502, detail=f"Import failed: {exc}") from exc


@app.get("/api/prices", response_model=PriceSeriesResponse)
def get_prices(
    start: date | None = None,
    end: date | None = None,
    symbol: str = Query(default="BTC-USD"),
    db: Session = Depends(get_db),
) -> PriceSeriesResponse:
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="start must be on or before end")
    return query_prices(db, symbol=symbol, start=start, end=end)


@app.get("/api/prices/stats", response_model=SeriesStats)
def get_price_stats(
    start: date | None = None,
    end: date | None = None,
    symbol: str = Query(default="BTC-USD"),
    db: Session = Depends(get_db),
) -> SeriesStats:
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="start must be on or before end")
    series = query_prices(db, symbol=symbol, start=start, end=end)
    return compute_stats(series)


@app.post("/api/explain/stream")
async def explain_stream(
    body: ExplainRequest,
    db: Session = Depends(get_db),
) -> StreamingResponse:
    if body.start and body.end and body.start > body.end:
        raise HTTPException(status_code=400, detail="start must be on or before end")

    series = query_prices(db, symbol=body.symbol, start=body.start, end=body.end)
    stats = compute_stats(series)
    source = explanation_source()

    async def event_generator():
        async for chunk in stream_openai_explanation(stats=stats, points=series.points):
            # SSE: one data event per text chunk
            safe = chunk.replace("\n", "\\n")
            yield f"data: {safe}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            # openai when OPENAI_API_KEY is set; may still fall back on API errors
            "X-Explanation-Source": source,
        },
    )

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.db import get_db, init_db
from app.schemas import (
    ExplainRequest,
    ImportJobAccepted,
    ImportJobStatus,
    ImportResult,
    PriceSeriesResponse,
    SeriesStats,
)
from app.services.cache import get_cached_prices
from app.services.explain import explanation_source, stream_openai_explanation
from app.services.import_prices import import_historical_prices
from app.services.jobs import enqueue_import_job, get_job, job_to_status
from app.services.limits import check_api_rate_limit, client_ip_from_headers
from app.services.prices import compute_stats, query_prices


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Ledgerline API",
    version="0.2.0",
    lifespan=lifespan,
)

settings = get_settings()
origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Per-IP application rate limits (general + stricter explain/import)."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path == "/health" or request.method == "OPTIONS":
            return await call_next(request)

        ip = client_ip_from_headers(
            {k.lower(): v for k, v in request.headers.items()},
            fallback=request.client.host if request.client else "unknown",
        )
        limited = check_api_rate_limit(ip=ip, path=path)
        if limited is not None:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Rate limit exceeded. Try again later.",
                    "limit": limited.limit,
                    "retry_after": limited.retry_after,
                },
                headers={
                    "Retry-After": str(limited.retry_after or 60),
                    "X-RateLimit-Limit": str(limited.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(limited.reset_at),
                },
            )
        return await call_next(request)


# Add RateLimit first (inner), CORS last (outer) so 429 responses still get CORS headers.
app.add_middleware(RateLimitMiddleware)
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


@app.post("/api/import", response_model=ImportJobAccepted | ImportResult)
def trigger_import(
    days: int = Query(default=365, ge=1, le=3650),
    sync: bool = Query(
        default=False,
        description="If true, run import inline (tests / debugging). "
        "Default enqueues a background job.",
    ),
    db: Session = Depends(get_db),
) -> ImportJobAccepted | ImportResult:
    if sync:
        try:
            return import_historical_prices(db, days=days)
        except Exception as exc:  # noqa: BLE001 — surface import failures cleanly
            raise HTTPException(status_code=502, detail=f"Import failed: {exc}") from exc

    try:
        return enqueue_import_job(db, days=days)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Enqueue failed: {exc}") from exc


@app.get("/api/import/jobs/{job_id}", response_model=ImportJobStatus)
def import_job_status(job_id: str, db: Session = Depends(get_db)) -> ImportJobStatus:
    job = get_job(db, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job_to_status(job)


@app.get("/api/prices", response_model=PriceSeriesResponse)
def get_prices(
    response: Response,
    start: date | None = None,
    end: date | None = None,
    symbol: str = Query(default="BTC-USD"),
    db: Session = Depends(get_db),
) -> PriceSeriesResponse:
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="start must be on or before end")

    cached = get_cached_prices(symbol=symbol, start=start, end=end)
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        return cached

    series = query_prices(db, symbol=symbol, start=start, end=end, use_cache=True)
    response.headers["X-Cache"] = "MISS"
    return series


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

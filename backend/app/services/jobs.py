"""Enqueue and process background historical import jobs."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

import httpx
import redis
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import ImportJob
from app.schemas import ImportJobAccepted, ImportJobStatus, ImportResult
from app.services.cache import invalidate_price_cache
from app.services.import_prices import import_historical_prices
from app.services.redis_client import redis_from_settings

logger = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue_import_job(
    db: Session,
    *,
    days: int = 365,
    settings: Settings | None = None,
    client: redis.Redis | None = None,
) -> ImportJobAccepted:
    cfg = settings or get_settings()
    job = ImportJob(
        id=str(uuid.uuid4()),
        status=STATUS_PENDING,
        days=days,
        attempts=0,
        max_attempts=cfg.import_max_attempts,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    r = client or redis_from_settings(cfg)
    try:
        r.rpush(cfg.import_queue_key, job.id)
    except redis.RedisError as exc:
        logger.error("Failed to enqueue job %s: %s", job.id, exc)
        job.status = STATUS_FAILED
        job.error = f"Failed to enqueue: {exc}"
        job.finished_at = _utcnow()
        db.commit()
        raise

    return ImportJobAccepted(job_id=job.id, status=job.status, days=job.days)


def get_job(db: Session, job_id: str) -> ImportJob | None:
    return db.get(ImportJob, job_id)


def job_to_status(job: ImportJob) -> ImportJobStatus:
    result = None
    if job.result_json:
        try:
            result = ImportResult.model_validate_json(job.result_json)
        except Exception:  # noqa: BLE001
            result = None
    return ImportJobStatus(
        job_id=job.id,
        status=job.status,
        days=job.days,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        error=job.error,
        result=result,
        created_at=job.created_at.isoformat() if job.created_at else None,
        started_at=job.started_at.isoformat() if job.started_at else None,
        finished_at=job.finished_at.isoformat() if job.finished_at else None,
    )


def process_import_job(
    db: Session,
    job_id: str,
    *,
    settings: Settings | None = None,
    http_client: httpx.Client | None = None,
    redis_client: redis.Redis | None = None,
) -> ImportJob:
    cfg = settings or get_settings()
    job = get_job(db, job_id)
    if job is None:
        raise ValueError(f"Unknown job id: {job_id}")

    if job.status == STATUS_SUCCEEDED:
        return job

    job.status = STATUS_RUNNING
    job.attempts += 1
    job.started_at = job.started_at or _utcnow()
    job.error = None
    db.commit()

    try:
        result = import_historical_prices(
            db, days=job.days, settings=cfg, client=http_client
        )
        job.result_json = result.model_dump_json()
        job.status = STATUS_SUCCEEDED
        job.finished_at = _utcnow()
        job.error = None
        db.commit()
        invalidate_price_cache(symbol=result.symbol, client=redis_client, settings=cfg)
        return job
    except Exception as exc:  # noqa: BLE001 — capture for job status / retry
        logger.exception("Import job %s failed (attempt %s)", job_id, job.attempts)
        job.error = str(exc)
        if job.attempts < job.max_attempts:
            job.status = STATUS_PENDING
            job.finished_at = None
            db.commit()
            r = redis_client or redis_from_settings(cfg)
            try:
                r.rpush(cfg.import_queue_key, job.id)
            except redis.RedisError as redis_exc:
                logger.error("Re-enqueue failed for %s: %s", job.id, redis_exc)
                job.status = STATUS_FAILED
                job.finished_at = _utcnow()
                job.error = f"{exc}; re-enqueue failed: {redis_exc}"
                db.commit()
        else:
            job.status = STATUS_FAILED
            job.finished_at = _utcnow()
            db.commit()
        return job


def claim_next_job_id(
    *,
    settings: Settings | None = None,
    client: redis.Redis | None = None,
    timeout_s: int = 5,
) -> str | None:
    cfg = settings or get_settings()
    r = client or redis_from_settings(cfg)
    try:
        item = r.blpop(cfg.import_queue_key, timeout=timeout_s)
    except redis.RedisError as exc:
        logger.warning("Queue pop failed: %s", exc)
        return None
    if not item:
        return None
    _key, job_id = item
    return str(job_id)

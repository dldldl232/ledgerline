"""Background worker: import queue + optional daily scheduled import.

Usage:
  cd backend
  PYTHONPATH=. python -m app.worker
"""

from __future__ import annotations

import logging
import signal
import time
from datetime import date, datetime, timezone

from app.config import get_settings
from app.db import SessionLocal, init_db
from app.services.jobs import claim_next_job_id, enqueue_import_job, process_import_job
from app.services.redis_client import redis_from_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [worker] %(message)s",
)
logger = logging.getLogger("ledgerline.worker")

_running = True


def _handle_signal(signum, _frame) -> None:
    global _running
    logger.info("Received signal %s — shutting down", signum)
    _running = False


def _maybe_enqueue_daily_import(redis_client) -> None:
    cfg = get_settings()
    if not cfg.enable_scheduled_import:
        return

    now = datetime.now(timezone.utc)
    if now.hour != cfg.scheduled_import_hour_utc:
        return

    stamp_key = f"ledgerline:scheduled_import:{now.date().isoformat()}"
    try:
        # Only one enqueue per UTC day
        if not redis_client.set(stamp_key, "1", nx=True, ex=60 * 60 * 36):
            return
    except Exception as exc:  # noqa: BLE001
        logger.warning("Scheduled import stamp failed: %s", exc)
        return

    db = SessionLocal()
    try:
        accepted = enqueue_import_job(
            db, days=cfg.scheduled_import_days, settings=cfg, client=redis_client
        )
        logger.info(
            "Enqueued scheduled daily import job=%s days=%s date=%s",
            accepted.job_id,
            accepted.days,
            date.today().isoformat(),
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Scheduled enqueue failed: %s", exc)
    finally:
        db.close()


def run_forever() -> None:
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    init_db()
    cfg = get_settings()
    redis_client = redis_from_settings(cfg)
    logger.info(
        "Worker started queue=%s scheduled=%s hour_utc=%s",
        cfg.import_queue_key,
        cfg.enable_scheduled_import,
        cfg.scheduled_import_hour_utc,
    )

    while _running:
        _maybe_enqueue_daily_import(redis_client)
        job_id = claim_next_job_id(
            settings=cfg, client=redis_client, timeout_s=5
        )
        if not job_id:
            continue

        db = SessionLocal()
        try:
            job = process_import_job(
                db, job_id, settings=cfg, redis_client=redis_client
            )
            logger.info(
                "Processed job=%s status=%s attempts=%s",
                job.id,
                job.status,
                job.attempts,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Worker crash processing %s: %s", job_id, exc)
            time.sleep(1)
        finally:
            db.close()

    logger.info("Worker stopped")


if __name__ == "__main__":
    run_forever()

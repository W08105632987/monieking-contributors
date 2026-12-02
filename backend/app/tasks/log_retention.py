"""Nightly prune of the three log tables that only grow (see app/core/log_retention.py for the safety rules).

Off switch:   LOG_RETENTION_ENABLED=false
Test run:     LOG_RETENTION_DRY_RUN=true   (only counts what WOULD be removed and logs it; deletes nothing)
Ages:         HEALTH_RETENTION_DAYS (default 7, minimum 3)   ANALYTICS_RETENTION_DAYS (default 60, minimum 14)
"""
import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy import text

from app.celery_app import celery_app
from app.core import log_retention as R
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal

log = logging.getLogger(__name__)


async def _prune_one(t: R.Target, days: int, dry_run: bool) -> int:
    cutoff = R.cutoff_for(datetime.now(timezone.utc), days)
    total = 0
    async with AsyncSessionLocal() as db:
        if dry_run:
            return int((await db.execute(text(R.count_sql(t)), {"cutoff": cutoff})).scalar() or 0)
        for _ in range(R.MAX_BATCHES_PER_TABLE):
            res = await db.execute(text(R.delete_batch_sql(t)), {"cutoff": cutoff, "batch": R.BATCH_SIZE})
            await db.commit()                       # one small transaction per batch
            n = res.rowcount or 0
            total += n
            if n < R.BATCH_SIZE:
                break
    return total


async def _run() -> dict:
    s = get_settings()
    if not s.LOG_RETENTION_ENABLED:
        return {"skipped": "LOG_RETENTION_ENABLED is false"}
    configured = {"health_check_results": s.HEALTH_RETENTION_DAYS, "analytics_events": s.ANALYTICS_RETENTION_DAYS,
                  "supplier_balance_log": s.SUPPLIER_BALANCE_LOG_RETENTION_DAYS}
    out: dict = {"dry_run": bool(s.LOG_RETENTION_DRY_RUN)}
    for t in R.TARGETS:
        days = R.clamp_days(configured[t.table], t.default_days, t.min_days)
        try:
            n = await _prune_one(t, days, bool(s.LOG_RETENTION_DRY_RUN))
        except Exception:  # noqa: BLE001 - one table failing must not stop the other, or anything else
            log.exception("log retention failed for %s", t.table)
            out[t.table] = "error"
            continue
        out[t.table] = {"keep_days": days, ("would_remove" if s.LOG_RETENTION_DRY_RUN else "removed"): n}
    log.info("log retention: %s", out)
    return out


@celery_app.task(name="app.tasks.log_retention.prune_log_tables")
def prune_log_tables():
    return asyncio.run(_run())

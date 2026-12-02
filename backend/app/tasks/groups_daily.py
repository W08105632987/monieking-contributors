"""MonieKing Groups: the daily run (obligations, overdue status, reminders, automatic payments, expired subscriptions, unclaimed-funds flags)."""
import asyncio

from app.celery_app import celery_app
from app.core.database import AsyncSessionLocal


async def _run() -> dict:
    from app.groups import admin
    from app.groups.settings_store import load_rules
    async with AsyncSessionLocal() as db:
        rules = await load_rules(db)
        if not rules.get("groups_enabled"):
            return {"skipped": "groups switched off"}
        try:
            out = await admin.run_daily(db, rules)
            await db.commit()
            return out
        except Exception:
            await db.rollback()
            raise


@celery_app.task(name="app.tasks.groups_daily.run_daily")
def run_daily():
    return asyncio.run(_run())

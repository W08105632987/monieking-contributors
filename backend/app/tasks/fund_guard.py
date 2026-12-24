"""Every minute: look for money in wallets that nothing legitimate put there (see services/fund_guard.py)."""
import asyncio

from app.celery_app import celery_app
from app.core.database import AsyncSessionLocal


async def _scan() -> dict:
    from app.services import fund_guard
    async with AsyncSessionLocal() as db:
        return await fund_guard.scan(db)


@celery_app.task(name="app.tasks.fund_guard.scan")
def scan():
    return asyncio.run(_scan())

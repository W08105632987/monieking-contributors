"""Reconcile bill payments against the Monnify wallet on a schedule and tell the directors when something does not add up."""
import asyncio
from datetime import datetime, timedelta, timezone

from app.celery_app import celery_app
from app.core.database import AsyncSessionLocal


async def _run(save: bool) -> dict:
    from app.services.alert_service import raise_alert
    from app.services.bill_reconciliation import run_reconciliation
    from app.services.monnify_center_service import WAT
    today = datetime.now(WAT).date()
    async with AsyncSessionLocal() as db:
        result = await run_reconciliation(db, today - timedelta(days=1), today, save=save)
    high = [f for f in result["findings"] if f["severity"] == "high" and not f.get("acknowledged")]
    if high:
        total = sum(f["amount_kobo"] or 0 for f in high)
        await raise_alert(
            severity="critical", category="bills_reconciliation",
            title=f"{len(high)} bill payment(s) do not match the Monnify wallet (₦{total/100:,.2f})",
            detail={"kinds": sorted({f["kind"] for f in high}), "open": "Director > Bills Center > Reconcile"},
            dedupe_key="bills-recon-high",
        )
    return {"findings": len(result["findings"]), "high": len(high), "balanced": result["summary"]["balanced"]}


@celery_app.task(name="app.tasks.bill_recon.reconcile_recent")
def reconcile_recent(save: bool = False):
    return asyncio.run(_run(save))


@celery_app.task(name="app.tasks.bill_recon.reconcile_and_record")
def reconcile_and_record():
    """The once-a-day run that is kept in the history."""
    return asyncio.run(_run(True))

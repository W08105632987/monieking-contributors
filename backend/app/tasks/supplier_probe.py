"""Every minute: a READ-ONLY health probe of GYKDATASUB (account + history). Never buys anything.
A failed probe pauses VTU before a customer finds out; clean probes reopen it; recovery triggers the history completeness check."""
import asyncio
import logging

from app.celery_app import celery_app

logger = logging.getLogger(__name__)


async def _run() -> dict:
    import uuid
    from app.integrations.gyk import get_vtu_provider
    from app.services import supplier_health

    vtu = get_vtu_provider()
    if not vtu.configured:
        return {"state": "not_configured"}
    state = await supplier_health.record_probe("vtu", await vtu.probe())
    if state.get("state") == "recovered":
        incident_id = uuid.UUID(str(state["incident_id"]))

        async def lookup(reference, since):
            return await vtu.find_purchase(phone="", since=since, reference=reference, cache_seconds=60)
        state["completeness"] = await supplier_health.completeness_check("vtu", incident_id, lookup=lookup)
        try:
            from app.services.alert_service import raise_alert
            c = state["completeness"]
            await raise_alert(severity="warning", category="provider", dedupe_key=f"incident-recovered:{incident_id}",
                              title="GYKDATASUB is working again. Payments caught in the outage need a decision",
                              detail={"history_complete": None if c.get("history_lossy") is None else (not c["history_lossy"]), **c, "open": "Director > Bills center > Incidents"})
        except Exception:  # noqa: BLE001
            pass
    return state


@celery_app.task(name="app.tasks.supplier_probe.probe_vtu")
def probe_vtu():
    return asyncio.run(_run())

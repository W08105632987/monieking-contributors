"""
Supplier health: pause a supplier BEFORE customers pile up behind it, and never refund on silence from a supplier that was broken.

The incident this is built from (GYKDATASUB, 30 Nov 2026): their `transactions` table crashed. Every history read answered HTTP 200
with a PHP error page; purchases came back unreadable and were (correctly) held as pending; but nothing counted those as the
supplier being unwell, so VTU stayed open for 5+ hours and kept taking money, and once repaired their history could have been
missing deliveries, which would have looked like "not found" and refunded customers who had already received their data.

Principles:
  1. NEVER SELL WHAT YOU CANNOT VERIFY. A supplier is paused when its purchase OR its history/verification path is unwell.
  2. Count infrastructure faults (unreadable reply, 5xx, timeout, database error text), not only clean refusals. A hard crash (a PHP
     fatal, a crashed table) pauses at once; anything else pauses after SUPPLIER_INFRA_TRIP_AFTER inside the window.
  3. A paused supplier reopens only after consecutive clean READ-ONLY probes. A probe never buys anything, so it never creates stuck money.
  4. Everything caught in the incident is tagged with it. While it is open the supplier's silence is NOT evidence. After it closes, silence
     only counts as evidence when the repaired history can be shown to be complete (every purchase we know was delivered reappears).
     Otherwise a person decides, or the payment is refunded at the incident cap (BILLS_INCIDENT_HOLD_HOURS).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

import app.core.database as database
from app.core.config import settings
from app.models.bill_center import SupplierBalanceLog, SupplierIncident
from app.models.bill_payment import BillPaymentRequest, BillPaymentStatus
from app.services import provider_router

logger = logging.getLogger("monieking.supplier_health")

PAUSE_SECONDS = 6 * 3600      # the pause outlives any outage's first hours; only a clean probe run reopens a supplier early
LINK_BACK_HOURS = 12          # on a trip, pending purchases this recent are tagged as caught in the incident


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _session():
    return database.AsyncSessionLocal()


async def open_incident(db, supplier: str, *, reason: str, kind: str) -> SupplierIncident:
    """Open (or return the already open) incident, pause the supplier and tag every recent pending purchase to it."""
    inc = (await db.execute(select(SupplierIncident).where(SupplierIncident.supplier == supplier, SupplierIncident.closed_at.is_(None)))).scalars().first()
    if inc is None:
        inc = SupplierIncident(supplier=supplier, trip_kind=kind, reason=reason[:500])
        db.add(inc)
        await db.flush()
        logger.error("[incident] %s paused automatically (%s): %s", supplier, kind, reason)
    await provider_router.mark_down(supplier, PAUSE_SECONDS, incident=True)
    await _link_pending(db, inc)
    await db.commit()
    return inc


async def _link_pending(db, inc: SupplierIncident) -> int:
    """Tag pending purchases of this supplier from the last hours. They keep their money held and are never refunded on silence."""
    rows = (await db.execute(select(BillPaymentRequest).where(
        BillPaymentRequest.provider == inc.supplier, BillPaymentRequest.status == BillPaymentStatus.PENDING,
        BillPaymentRequest.incident_id.is_(None), BillPaymentRequest.created_at >= inc.opened_at - timedelta(hours=LINK_BACK_HOURS),
    ))).scalars().all()
    for r in rows:
        r.incident_id = inc.id
        if r.needs_review_at is None:
            r.needs_review_at = _now()
    return len(rows)


async def note_infra_fault(supplier: str, *, fatal: bool = False, reason: str = "") -> uuid.UUID | None:
    """One infrastructure fault from a supplier. Returns the incident id if this (or an earlier fault) has it paused."""
    tripped = fatal
    if not tripped:
        try:
            r = await provider_router._redis()
            key = f"prov:infra:{supplier}"
            n = int(await r.incr(key))
            if n == 1:
                await r.expire(key, settings.SUPPLIER_INFRA_WINDOW_SECONDS)
            tripped = n >= settings.SUPPLIER_INFRA_TRIP_AFTER
        except Exception:  # noqa: BLE001 -- no Redis: fall back to the database's own picture
            tripped = False
    if not tripped:
        return None
    async with _session() as db:
        inc = await open_incident(db, supplier, reason=reason or "unreadable replies", kind="fatal" if fatal else "repeated")
        try:
            from app.services.alert_service import raise_alert
            await raise_alert(severity="critical", category="provider", dedupe_key=f"incident:{inc.id}",
                              title=f"{supplier.upper()} was paused automatically: its platform is failing",
                              detail={"reason": (reason or "")[:300], "kind": inc.trip_kind, "next": "Bills center > Incidents"})
        except Exception:  # noqa: BLE001
            pass
        return inc.id


async def open_incident_id(supplier: str) -> uuid.UUID | None:
    async with _session() as db:
        inc = (await db.execute(select(SupplierIncident.id).where(SupplierIncident.supplier == supplier, SupplierIncident.closed_at.is_(None)))).first()
        return inc[0] if inc else None


async def record_probe(supplier: str, probe: dict) -> dict:
    """Feed one read-only probe result into the state machine. Returns {"state": "healthy|tripped|paused|recovered", ...}."""
    ok = bool(probe.get("ok"))
    async with _session() as db:
        inc = (await db.execute(select(SupplierIncident).where(SupplierIncident.supplier == supplier, SupplierIncident.closed_at.is_(None)))).scalars().first()
        if ok and probe.get("balance_naira") is not None:
            db.add(SupplierBalanceLog(supplier=supplier, balance_kobo=int(round(float(probe["balance_naira"]) * 100))))
            await db.commit()
        if inc is None:
            if ok:
                return {"state": "healthy"}
            await db.commit()
        else:
            if not ok:
                inc.clean_probes = 0
                await provider_router.mark_down(supplier, PAUSE_SECONDS, incident=True)      # keep it paused for as long as probes keep failing
                await _link_pending(db, inc)
                await db.commit()
                return {"state": "paused", "incident_id": str(inc.id)}
            inc.clean_probes += 1
            if inc.clean_probes < settings.SUPPLIER_CLEAN_PROBES_TO_REOPEN:
                await provider_router.mark_down(supplier, PAUSE_SECONDS, incident=True)
                await db.commit()
                return {"state": "paused", "incident_id": str(inc.id), "clean_probes": inc.clean_probes}
            inc.closed_at = _now()
            await db.commit()
            incident_id = inc.id
            await provider_router.clear_down(supplier)
            logger.warning("[incident] %s recovered after %s clean probes", supplier, settings.SUPPLIER_CLEAN_PROBES_TO_REOPEN)
            return {"state": "recovered", "incident_id": str(incident_id)}
    # no open incident and the probe failed: it counts as an infrastructure fault (a hard crash trips at once)
    iid = await note_infra_fault(supplier, fatal=bool(probe.get("fatal")), reason=str(probe.get("why") or "health probe failed"))
    return {"state": "tripped" if iid else "healthy", "incident_id": str(iid) if iid else None}


async def completeness_check(supplier: str, incident_id: uuid.UUID, *, lookup) -> dict:   # lookup(reference, since) -> outcome | None
    """After a supplier recovers: is its repaired history complete? `lookup(reference) -> outcome dict | None` is a history lookup by
    the supplier reference we stored for a purchase we KNOW was delivered. If those reappear, silence about other purchases is proof;
    if some are missing the history lost rows and silence proves nothing."""
    async with _session() as db:
        inc = await db.get(SupplierIncident, incident_id)
        if inc is None:
            return {}
        since = inc.opened_at - timedelta(hours=1)
        anchors = (await db.execute(select(BillPaymentRequest.provider_reference).where(
            BillPaymentRequest.provider == supplier, BillPaymentRequest.status == BillPaymentStatus.COMPLETED,
            BillPaymentRequest.provider_reference.isnot(None), BillPaymentRequest.vend_sent_at >= inc.opened_at - timedelta(hours=1),
            BillPaymentRequest.vend_sent_at <= (inc.closed_at or _now()),
        ).order_by(BillPaymentRequest.vend_sent_at.desc()).limit(40))).scalars().all()
    checked = missing = unreadable = 0
    for ref in anchors:
        outcome = await lookup(ref, since)
        if outcome is None:
            unreadable += 1
            continue
        checked += 1
        if outcome.get("vendStatus") == "NOT_FOUND":
            missing += 1
    async with _session() as db:
        inc = await db.get(SupplierIncident, incident_id)
        inc.anchors_checked, inc.anchors_missing, inc.completeness_checked_at = checked, missing, _now()
        # TRUE: rows we know exist are gone. FALSE: enough known rows reappeared. NULL: too few anchors or unreadable: unknown.
        inc.history_lossy = True if missing else (False if checked >= settings.SUPPLIER_MIN_ANCHORS and unreadable == 0 else None)
        await db.commit()
        return {"checked": checked, "missing": missing, "unreadable": unreadable, "history_lossy": inc.history_lossy}


async def incident_for(db, supplier: str, since: datetime | None) -> SupplierIncident | None:
    """The incident (open, or closed after `since`) that overlaps the time a purchase has been waiting. None = the supplier was healthy throughout."""
    q = select(SupplierIncident).where(SupplierIncident.supplier == supplier)
    if since is not None:
        q = q.where((SupplierIncident.closed_at.is_(None)) | (SupplierIncident.closed_at >= since))
    return (await db.execute(q.order_by(SupplierIncident.opened_at.desc()).limit(1))).scalars().first()


def silence_is_proof(incident: SupplierIncident | None, vend_sent_at: datetime | None) -> bool:
    """May the supplier's NOT_FOUND (or its silence) be read as 'this purchase was not made'?"""
    if incident is None:
        return True                              # healthy throughout: absence in a readable history is real evidence
    if incident.closed_at is None or incident.history_lossy is not False:
        return False                             # still broken, or the repaired history is lossy or unchecked: absence proves nothing
    if vend_sent_at is not None and vend_sent_at.tzinfo is None:
        vend_sent_at = vend_sent_at.replace(tzinfo=timezone.utc)
    closed = incident.closed_at if incident.closed_at.tzinfo else incident.closed_at.replace(tzinfo=timezone.utc)
    return _now() - closed >= timedelta(minutes=10)   # give the repaired history time to catch up before reading silence as proof

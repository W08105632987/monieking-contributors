"""
Bills Operations Center: everything a director needs about airtime, data and bill payments in one place.
Reads are plain queries; the three actions (re-check, refund, complete) reuse the exact functions the app already settles with,
so a director's decision goes through the same locks, the same single refund and the same audit trail as an automatic one.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill_center import BillReconRun, MonnifyWalletEvent
from app.models.bill_payment import Biller, BillPaymentRequest, BillPaymentStatus
from app.models.user import User
from app.models.wallet import Wallet, WalletTransaction
from app.services import bill_payment_service as bps
from app.utils.audit import log_action


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _age_minutes(dt: datetime | None) -> int | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, int((_now() - dt).total_seconds() // 60))


def row(r: BillPaymentRequest, biller: Biller | None, customer: User | None) -> dict:
    return {
        "id": str(r.id), "status": r.status.value if hasattr(r.status, "value") else str(r.status),
        "provider": r.provider or "monnify", "category": biller.category.value if biller and hasattr(biller.category, "value") else None,
        "biller": biller.name if biller else None, "product": biller.product_name if biller else None,
        "customer_id": str(r.customer_id), "customer_name": customer.full_name if customer else None,
        "customer_phone": customer.phone_number if customer else None, "target": r.customer_reference,
        "amount_kobo": r.amount_kobo, "vend_amount_kobo": r.vend_amount_kobo,
        "created_at": r.created_at.isoformat() if r.created_at else None, "age_minutes": _age_minutes(r.created_at),
        "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        "last_checked_at": r.last_checked_at.isoformat() if r.last_checked_at else None,
        "needs_review": r.needs_review_at is not None, "never_sent": r.vend_sent_at is None,
        "failure_reason": r.failure_reason, "monnify_reference": r.monnify_transaction_reference,
        "supplier_reference": r.provider_reference, "failed_over_from": r.failed_over_from,
    }


async def overview(db: AsyncSession) -> dict:
    since = _now() - timedelta(hours=24)
    P = BillPaymentStatus
    pend = (await db.execute(select(func.count(), func.min(BillPaymentRequest.created_at)).where(BillPaymentRequest.status == P.PENDING))).one()
    review = (await db.execute(select(func.count()).where(BillPaymentRequest.status == P.PENDING, BillPaymentRequest.needs_review_at.isnot(None)))).scalar_one()
    held = (await db.execute(select(func.count()).where(BillPaymentRequest.status == P.PENDING, BillPaymentRequest.failure_reason.like("%refund%")))).scalar_one()
    never_sent = (await db.execute(select(func.count()).where(BillPaymentRequest.status == P.PENDING, BillPaymentRequest.vend_sent_at.is_(None)))).scalar_one()

    suppliers: dict = {}
    for provider, status, n in (await db.execute(select(BillPaymentRequest.provider, BillPaymentRequest.status, func.count())
                                                 .where(BillPaymentRequest.created_at >= since).group_by(BillPaymentRequest.provider, BillPaymentRequest.status))).all():
        s = suppliers.setdefault(provider or "monnify", {"completed": 0, "failed": 0, "pending": 0})
        s[status.value if hasattr(status, "value") else str(status)] += n
    for s in suppliers.values():
        done = s["completed"] + s["failed"]
        s["success_rate"] = round(s["completed"] * 100 / done) if done else None

    money = (await db.execute(select(
        func.coalesce(func.sum(func.coalesce(BillPaymentRequest.amount_charged_kobo, BillPaymentRequest.amount_kobo)), 0),
        func.coalesce(func.sum(BillPaymentRequest.commission_kobo), 0), func.coalesce(func.sum(BillPaymentRequest.markup_kobo), 0), func.count(),
    ).where(BillPaymentRequest.status == P.COMPLETED, BillPaymentRequest.created_at >= since))).one()

    wallets = {"monnify": {"reachable": False}, "gyk": {"reachable": False}}
    try:
        from app.services.monnify_center_service import wallet_snapshot
        wallets["monnify"] = await wallet_snapshot()
    except Exception:  # noqa: BLE001
        pass
    try:
        from app.integrations.gyk import get_vtu_provider
        gyk = get_vtu_provider()
        if gyk.configured:
            bal = await gyk.wallet_balance()
            wallets["gyk"] = {"reachable": bal is not None, "balance_kobo": None if bal is None else int(round(bal * 100))}
    except Exception:  # noqa: BLE001
        pass

    last_event = (await db.execute(select(func.max(MonnifyWalletEvent.received_at)).where(MonnifyWalletEvent.source == "webhook"))).scalar_one()
    events_24h = (await db.execute(select(func.count()).where(MonnifyWalletEvent.received_at >= since))).scalar_one()
    run = (await db.execute(select(BillReconRun).order_by(BillReconRun.created_at.desc()).limit(1))).scalar_one_or_none()

    open_inc = (await db.execute(select(SupplierIncident).where(SupplierIncident.closed_at.is_(None)).order_by(SupplierIncident.opened_at.desc()).limit(1))).scalars().first()
    return {
        "as_of": _now().isoformat(),
        "active_incident": None if open_inc is None else {"id": str(open_inc.id), "supplier": open_inc.supplier, "opened_at": open_inc.opened_at.isoformat(),
                                                          "reason": open_inc.reason, "trip_kind": open_inc.trip_kind},
        "pending": {"count": pend[0], "oldest_minutes": _age_minutes(pend[1]), "needs_review": review, "refund_on_hold": held, "never_sent": never_sent},
        "suppliers_24h": suppliers,
        "money_24h": {"sales_kobo": int(money[0]), "commission_kobo": int(money[1]), "markup_kobo": int(money[2]), "completed": int(money[3])},
        "wallets": wallets,
        "wallet_events": {"last_webhook_at": last_event.isoformat() if last_event else None, "count_24h": events_24h},
        "reconciliation": None if run is None else {"id": str(run.id), "ran_at": run.created_at.isoformat(), "period_start": run.period_start.isoformat(),
                                                    "period_end": run.period_end.isoformat(), "summary": run.summary},
    }


async def queue(db: AsyncSession, *, limit: int = 100) -> list[dict]:
    q = (select(BillPaymentRequest, Biller, User).join(Biller, Biller.id == BillPaymentRequest.biller_id).join(User, User.id == BillPaymentRequest.customer_id)
         .where(BillPaymentRequest.status == BillPaymentStatus.PENDING).order_by(BillPaymentRequest.created_at).limit(limit))
    return [row(r, b, u) for r, b, u in (await db.execute(q)).all()]


async def search(db: AsyncSession, q: str, *, limit: int = 30) -> list[dict]:
    q = q.strip()
    if len(q) < 3:
        return []
    like = f"%{q}%"
    conds = [BillPaymentRequest.customer_reference.ilike(like), BillPaymentRequest.provider_reference == q,
             BillPaymentRequest.monnify_transaction_reference == q, User.phone_number.ilike(like), User.full_name.ilike(like)]
    try:
        conds.append(BillPaymentRequest.id == uuid.UUID(q))
    except ValueError:
        pass
    stmt = (select(BillPaymentRequest, Biller, User).join(Biller, Biller.id == BillPaymentRequest.biller_id).join(User, User.id == BillPaymentRequest.customer_id)
            .where(or_(*conds)).order_by(BillPaymentRequest.created_at.desc()).limit(limit))
    return [row(r, b, u) for r, b, u in (await db.execute(stmt)).all()]


async def detail(db: AsyncSession, request_id: uuid.UUID) -> dict:
    r = await db.get(BillPaymentRequest, request_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    biller, customer = await db.get(Biller, r.biller_id), await db.get(User, r.customer_id)
    wallet = (await db.execute(select(Wallet).where(Wallet.owner_id == r.customer_id))).scalar_one_or_none()
    txs = []
    if wallet:
        refs = [bps._debit_reference(r), bps._reversal_reference(r)]
        txs = (await db.execute(select(WalletTransaction).where(WalletTransaction.wallet_id == wallet.id, WalletTransaction.reference.in_(refs))
                                .order_by(WalletTransaction.created_at))).scalars().all()
    refs = [x for x in (r.monnify_transaction_reference, str(r.id), r.provider_reference) if x]
    events = (await db.execute(select(MonnifyWalletEvent).where(or_(MonnifyWalletEvent.matched_request_id == r.id, MonnifyWalletEvent.reference.in_(refs)))
                               .order_by(MonnifyWalletEvent.occurred_at))).scalars().all()

    def at(dt): return dt.isoformat() if dt else None
    timeline = [{"at": at(r.created_at), "what": "Customer paid: wallet debited, payment recorded as pending"}]
    for t in txs:
        if t.reference == bps._debit_reference(r):
            timeline[0]["what"] = f"Customer wallet debited ₦{t.amount_kobo/100:,.2f}"
        else:
            timeline.append({"at": at(t.created_at), "what": f"Customer wallet refunded ₦{t.amount_kobo/100:,.2f}"})
    timeline.append({"at": at(r.vend_sent_at), "what": "Sent to the supplier" if r.vend_sent_at else "NEVER sent to the supplier"})
    if r.last_checked_at:
        timeline.append({"at": at(r.last_checked_at), "what": "Last checked with the supplier"})
    for e in events:
        timeline.append({"at": at(e.occurred_at), "what": f"Monnify wallet {e.direction}: ₦{e.amount_kobo/100:,.2f} ({e.match_kind or 'by reference'})"})
    if r.needs_review_at:
        timeline.append({"at": at(r.needs_review_at), "what": "Flagged for review"})
    if r.completed_at:
        timeline.append({"at": at(r.completed_at), "what": f"Settled: {getattr(r.status, 'value', r.status)}"})
    timeline = sorted((t for t in timeline if t["at"]), key=lambda t: t["at"])
    return {**row(r, biller, customer), "token_issued": bool(r.token), "commission_kobo": r.commission_kobo, "markup_kobo": r.markup_kobo,
            "customer_wallet": [{"reference": t.reference, "type": getattr(t.type, "value", t.type), "amount_kobo": t.amount_kobo, "at": at(t.created_at)} for t in txs],
            "monnify_wallet": [{"id": str(e.id), "direction": e.direction, "amount_kobo": e.amount_kobo, "reference": e.reference, "at": at(e.occurred_at), "source": e.source} for e in events],
            "timeline": timeline}


async def _lock_pending(db: AsyncSession, request_id: uuid.UUID) -> BillPaymentRequest:
    r = (await db.execute(select(BillPaymentRequest).where(BillPaymentRequest.id == request_id).with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()
    if r is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    if r.status != BillPaymentStatus.PENDING:
        current = getattr(r.status, "value", r.status)      # read BEFORE the rollback: afterwards the row is expired
        await db.rollback()
        raise HTTPException(status_code=409, detail=f"This payment is already {current}; nothing to do.")
    return r


async def recheck(db: AsyncSession, request_id: uuid.UUID, director: User) -> dict:
    r = await bps.resolve_pending_bill(db, request_id)
    if r is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    await log_action(db, actor_id=director.id, action="bill_center.recheck", entity_type="bill_payment_request", entity_id=str(request_id), new_value={"status": str(getattr(r.status, "value", r.status))})
    await db.commit()
    return await detail(db, request_id)


async def force_refund(db: AsyncSession, request_id: uuid.UUID, director: User, note: str) -> dict:
    """A director decides this payment will not be delivered (for example Monnify confirmed a failure by phone). Same single,
    idempotent refund as the automatic one. The note is mandatory and stored in the audit trail."""
    note = (note or "").strip()
    if len(note) < 10:
        raise HTTPException(status_code=422, detail="Write why (at least 10 characters): this is recorded against your name.")
    r = await _lock_pending(db, request_id)
    await bps._apply_outcome(db, r, "FAILED", {"message": "director decision"}, notify=True)
    if r.status != BillPaymentStatus.FAILED:
        await db.rollback()
        raise HTTPException(status_code=409, detail="The refund could not be completed (for example the wallet is frozen). Nothing was changed.")
    await log_action(db, actor_id=director.id, action="bill_center.force_refund", entity_type="bill_payment_request", entity_id=str(request_id),
                     new_value={"note": note[:300], "amount_kobo": r.amount_kobo})
    await db.commit()
    return await detail(db, request_id)


async def force_complete(db: AsyncSession, request_id: uuid.UUID, director: User, note: str, supplier_reference: str | None) -> dict:
    """A director confirms the purchase WAS delivered (for example the supplier showed it on their statement)."""
    note = (note or "").strip()
    if len(note) < 10:
        raise HTTPException(status_code=422, detail="Write why (at least 10 characters): this is recorded against your name.")
    r = await _lock_pending(db, request_id)
    result = {"vendStatus": "SUCCESS", "transactionReference": (supplier_reference or "").strip() or None}
    await bps._apply_outcome(db, r, "SUCCESS", result, notify=True)
    if r.status != BillPaymentStatus.COMPLETED:
        await db.rollback()
        raise HTTPException(status_code=409, detail="This product needs a token from the supplier before it can be completed. Re-check it instead.")
    await log_action(db, actor_id=director.id, action="bill_center.force_complete", entity_type="bill_payment_request", entity_id=str(request_id),
                     new_value={"note": note[:300], "supplier_reference": (supplier_reference or "")[:120]})
    await db.commit()
    return await detail(db, request_id)


async def events(db: AsyncSession, *, direction: str | None, matched: str | None, limit: int, offset: int) -> dict:
    q = select(MonnifyWalletEvent)
    if direction in ("debit", "credit"):
        q = q.where(MonnifyWalletEvent.direction == direction)
    if matched == "yes":
        q = q.where(MonnifyWalletEvent.matched_request_id.isnot(None))
    elif matched == "no":
        q = q.where(MonnifyWalletEvent.matched_request_id.is_(None))
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await db.execute(q.order_by(MonnifyWalletEvent.occurred_at.desc()).limit(limit).offset(offset))).scalars().all()
    return {"total": total, "items": [{"id": str(e.id), "source": e.source, "direction": e.direction, "amount_kobo": e.amount_kobo, "reference": e.reference,
                                       "narration": e.narration, "balance_after_kobo": e.balance_after_kobo, "at": e.occurred_at.isoformat(),
                                       "request_id": str(e.matched_request_id) if e.matched_request_id else None, "match_kind": e.match_kind} for e in rows]}


# ───────────────────────── Supplier incidents (an outage and everything caught in it) ─────────────────────────
from app.models.bill_center import SupplierBalanceLog, SupplierIncident  # noqa: E402


def _inc_row(i: SupplierIncident, caught: int = 0, still_pending: int = 0) -> dict:
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {"id": str(i.id), "supplier": i.supplier, "opened_at": iso(i.opened_at), "closed_at": iso(i.closed_at), "trip_kind": i.trip_kind,
            "reason": i.reason, "clean_probes": i.clean_probes, "history_lossy": i.history_lossy, "anchors_checked": i.anchors_checked,
            "anchors_missing": i.anchors_missing, "resolved_at": iso(i.resolved_at), "resolved_by": str(i.resolved_by) if i.resolved_by else None,
            "caught": caught, "still_pending": still_pending}


async def incidents(db: AsyncSession, *, limit: int = 20) -> list[dict]:
    rows = (await db.execute(select(SupplierIncident).order_by(SupplierIncident.opened_at.desc()).limit(limit))).scalars().all()
    out = []
    for i in rows:
        counts = (await db.execute(select(func.count(), func.count().filter(BillPaymentRequest.status == BillPaymentStatus.PENDING))
                                   .where(BillPaymentRequest.incident_id == i.id))).one()
        out.append(_inc_row(i, counts[0], counts[1]))
    return out


async def _incident_or_404(db: AsyncSession, incident_id: uuid.UUID) -> SupplierIncident:
    i = (await db.execute(select(SupplierIncident).where(SupplierIncident.id == incident_id))).scalar_one_or_none()
    if i is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return i


async def incident_detail(db: AsyncSession, incident_id: uuid.UUID) -> dict:
    """The incident, every payment caught in it (what to look up on the supplier's statement), and the supplier-balance trail around it."""
    i = await _incident_or_404(db, incident_id)
    reqs = (await db.execute(select(BillPaymentRequest).where(BillPaymentRequest.incident_id == i.id).order_by(BillPaymentRequest.created_at))).scalars().all()
    payments = []
    for r in reqs:
        payments.append({"id": str(r.id), "created_at": r.created_at.isoformat(), "status": getattr(r.status, "value", str(r.status)),
                         "phone": r.customer_reference, "amount_kobo": r.amount_kobo, "supplier_cost_kobo": r.vend_amount_kobo,
                         "reference": r.provider_reference,
                         "vend_sent": r.vend_sent_at is not None})
    lo = i.opened_at - timedelta(hours=2)
    hi = (i.closed_at or _now()) + timedelta(hours=2)
    bal = (await db.execute(select(SupplierBalanceLog).where(SupplierBalanceLog.supplier == i.supplier, SupplierBalanceLog.at >= lo, SupplierBalanceLog.at <= hi)
                            .order_by(SupplierBalanceLog.at))).scalars().all()
    pending = [p for p in reqs if p.status == BillPaymentStatus.PENDING and p.vend_sent_at is not None]
    expected_spend = sum(int(p.vend_amount_kobo or 0) for p in pending)
    drop = None
    if len(bal) >= 2:
        drop = int(bal[0].balance_kobo) - int(bal[-1].balance_kobo)
    return {**_inc_row(i, len(reqs), sum(1 for p in reqs if p.status == BillPaymentStatus.PENDING)), "payments": payments,
            "balance_trail": [{"at": b.at.isoformat(), "balance_kobo": int(b.balance_kobo)} for b in bal],
            # ADVISORY ONLY: top-ups or other sales inside the window distort it. It is a hint for the phone call to the supplier, not proof.
            "forensics": {"pending_with_vend_sent": len(pending), "pending_cost_kobo": expected_spend, "balance_drop_kobo": drop}}


async def incident_csv(db: AsyncSession, incident_id: uuid.UUID) -> str:
    import csv, io
    d = await incident_detail(db, incident_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time", "phone", "amount_naira", "supplier_cost_naira", "our_reference", "status"])
    for p in d["payments"]:
        w.writerow([p["created_at"], p["phone"], p["amount_kobo"] / 100, "" if p["supplier_cost_kobo"] is None else p["supplier_cost_kobo"] / 100, p["reference"] or "", p["status"]])
    return buf.getvalue()


async def bulk_resolve(db: AsyncSession, incident_id: uuid.UUID, director: User, decisions: list[dict], note: str, *, dry_run: bool = True) -> dict:
    """Apply many delivered/refund decisions at once, after checking the supplier's statement. DRY RUN BY DEFAULT: it only reports what it would do.
    Each item goes through the same single, idempotent path as the one-by-one buttons, so repeating a call can never pay anyone twice."""
    note = (note or "").strip()
    if len(note) < 10:
        raise HTTPException(status_code=422, detail="Write why (at least 10 characters): this is recorded against your name.")
    i = await _incident_or_404(db, incident_id)
    inc_id = i.id                      # a refused item rolls the session back and expires `i`: keep what we need as plain values
    if len(decisions) > 500:
        raise HTTPException(status_code=422, detail="At most 500 decisions per call.")
    results, ids = [], {d["id"] for d in decisions}
    owned = {str(x) for x in (await db.execute(select(BillPaymentRequest.id).where(BillPaymentRequest.incident_id == inc_id, BillPaymentRequest.id.in_([uuid.UUID(str(x)) for x in ids])))).scalars().all()}
    for d in decisions:
        rid, what = str(d["id"]), d.get("decision")
        if rid not in owned:
            results.append({"id": rid, "result": "skipped", "why": "not part of this incident"})
        elif what not in ("delivered", "refund"):
            results.append({"id": rid, "result": "skipped", "why": "decision must be delivered or refund"})
        elif dry_run:
            results.append({"id": rid, "result": "would_" + what})
        else:
            try:
                if what == "delivered":
                    await force_complete(db, uuid.UUID(rid), director, note, d.get("supplier_reference"))
                else:
                    await force_refund(db, uuid.UUID(rid), director, note)
                results.append({"id": rid, "result": what})
            except HTTPException as e:
                results.append({"id": rid, "result": "skipped", "why": e.detail})
    summary = {k: sum(1 for r in results if r["result"] == k) for k in {r["result"] for r in results}}
    if not dry_run:
        await log_action(db, actor_id=director.id, action="bill_center.incident_bulk_resolve", entity_type="supplier_incident", entity_id=str(inc_id),
                         new_value={"note": note[:300], "summary": summary})
        await db.commit()
    return {"dry_run": dry_run, "summary": summary, "results": results}


async def mark_incident_resolved(db: AsyncSession, incident_id: uuid.UUID, director: User, note: str) -> dict:
    """Close the books on an incident once every payment is decided. Refuses while any are still pending."""
    note = (note or "").strip()
    if len(note) < 10:
        raise HTTPException(status_code=422, detail="Write why (at least 10 characters): this is recorded against your name.")
    i = await _incident_or_404(db, incident_id)
    if i.closed_at is None:
        raise HTTPException(status_code=409, detail="The supplier is still paused; this incident is not over yet.")
    left = (await db.execute(select(func.count()).where(BillPaymentRequest.incident_id == i.id, BillPaymentRequest.status == BillPaymentStatus.PENDING))).scalar_one()
    if left:
        raise HTTPException(status_code=409, detail=f"{left} payment(s) in this incident are still pending. Decide them first.")
    i.resolved_at, i.resolved_by = _now(), director.id
    await log_action(db, actor_id=director.id, action="bill_center.incident_resolved", entity_type="supplier_incident", entity_id=str(i.id), new_value={"note": note[:300]})
    await db.commit()
    return _inc_row(i)

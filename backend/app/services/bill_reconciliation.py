"""
Reconciliation: do our bill payments agree with what the Monnify wallet actually did?

Three records should tell one story: OUR REQUESTS (what we sold and what we told the customer), OUR LEDGER (what we debited and
refunded), and the MONNIFY WALLET (what Monnify took for each vend and gave back for each failure). A mismatch is either money
leaking or a customer treated wrongly, so each one becomes a finding a director can see, assign and close.

`reconcile()` is pure (plain data in, findings out) so every rule below is unit-tested without a database.

How an event is tied to a request:  1) by reference (their reference, ours, or the supplier's)  2) otherwise by exact amount
within a few minutes of the moment we sent the vend, nearest first, each event used once.

Findings (severity):
  completed_no_debit     high    customer was given the service but the Monnify wallet was never debited for it
  failed_not_reversed    high    we refunded the customer, but Monnify has not returned the money to our wallet
  delivered_but_reversed high    Monnify returned the money (vend failed) yet we told the customer it succeeded
  amount_mismatch        medium  Monnify took a different amount from what we expected
  stuck_debited          medium  money has left our wallet and the payment is still pending
  unmatched_debit        info    a wallet debit that is not any bill payment (withdrawals and payouts also appear here)
Only requests inside the span the wallet events actually cover are judged, so a young webhook never raises false alarms.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill_center import BillReconAck, BillReconRun, MonnifyWalletEvent
from app.models.bill_payment import BillPaymentRequest, BillPaymentStatus

MATCH_WINDOW = timedelta(minutes=10)
REVERSAL_WINDOW = timedelta(hours=48)
SETTLE_BUFFER = timedelta(minutes=15)       # a request this young may still be on its way: not judged yet

SEVERITY = {"completed_no_debit": "high", "failed_not_reversed": "high", "delivered_but_reversed": "high",
            "amount_mismatch": "medium", "stuck_debited": "medium", "unmatched_debit": "info"}


def _finding(kind: str, *, request: dict | None = None, event: dict | None = None, detail: str, amount_kobo: int | None = None) -> dict:
    key = f"{kind}:{(request or {}).get('id') or (event or {}).get('id')}"
    return {"key": key, "kind": kind, "severity": SEVERITY[kind], "detail": detail, "amount_kobo": amount_kobo,
            "request_id": str(request["id"]) if request else None, "event_id": str(event["id"]) if event else None,
            "reference": (event or {}).get("reference") or (request or {}).get("reference")}


def expected_debit(request: dict) -> int:
    """What Monnify should have taken for this vend: the vended amount (the customer's price includes our markup)."""
    return int(request.get("vend_amount_kobo") or request["amount_kobo"])


def reconcile(requests: list[dict], events: list[dict], *, now: datetime | None = None) -> dict:
    """requests: id, status, provider, amount_kobo, vend_amount_kobo, created_at, vend_sent_at, refs (list of strings)
    events:   id, direction, amount_kobo, reference, occurred_at
    Returns {"findings": [...], "summary": {...}, "matches": {event_id: (request_id, kind)}}"""
    now = now or datetime.now(timezone.utc)
    monnify = [r for r in requests if r.get("provider", "monnify") == "monnify" and r.get("vend_sent_at")]
    debits = sorted((e for e in events if e["direction"] == "debit"), key=lambda e: e["occurred_at"])
    credits = sorted((e for e in events if e["direction"] == "credit"), key=lambda e: e["occurred_at"])

    coverage = None
    if events:
        coverage = (min(e["occurred_at"] for e in events), max(e["occurred_at"] for e in events))

    used: set = set()
    debit_of: dict = {}          # request id -> (event, how)
    by_ref = {}
    for e in debits:
        if e.get("reference"):
            by_ref.setdefault(e["reference"], []).append(e)
    # 1) reference
    for r in monnify:
        for ref in r.get("refs") or []:
            hit = next((e for e in by_ref.get(ref, []) if e["id"] not in used), None)
            if hit:
                used.add(hit["id"]); debit_of[r["id"]] = (hit, "reference"); break
    # 2) amount and time, nearest first
    candidates = []
    for r in monnify:
        if r["id"] in debit_of:
            continue
        for e in debits:
            if e["id"] in used or e["amount_kobo"] != expected_debit(r):
                continue
            gap = abs(e["occurred_at"] - r["vend_sent_at"])
            if gap <= MATCH_WINDOW:
                candidates.append((gap, str(r["id"]), str(e["id"]), r, e))
    for _, _, _, r, e in sorted(candidates, key=lambda c: c[:3]):
        if r["id"] in debit_of or e["id"] in used:
            continue
        used.add(e["id"]); debit_of[r["id"]] = (e, "amount+time")

    credit_used: set = set()
    def reversal_for(debit: dict):
        for c in credits:
            if c["id"] in credit_used or c["amount_kobo"] != debit["amount_kobo"]:
                continue
            if debit["occurred_at"] <= c["occurred_at"] <= debit["occurred_at"] + REVERSAL_WINDOW:
                same_ref = bool(c.get("reference")) and c.get("reference") == debit.get("reference")
                return c, same_ref
        return None, False

    findings: list[dict] = []
    judged = matched = 0
    wallet_debit_total = our_debit_total = 0
    for r in monnify:
        in_cover = bool(coverage) and coverage[0] + timedelta(minutes=2) <= r["vend_sent_at"] and r["vend_sent_at"] <= min(coverage[1], now) - SETTLE_BUFFER
        got = debit_of.get(r["id"])
        if got:
            matched += 1
            event = got[0]
            wallet_debit_total += event["amount_kobo"]; our_debit_total += expected_debit(r)
            rev, _ = reversal_for(event)
            if rev:
                credit_used.add(rev["id"])
            if event["amount_kobo"] != expected_debit(r):
                findings.append(_finding("amount_mismatch", request=r, event=event, amount_kobo=event["amount_kobo"] - expected_debit(r),
                                         detail=f"Monnify took ₦{event['amount_kobo']/100:,.2f}; we expected ₦{expected_debit(r)/100:,.2f}."))
            if r["status"] == BillPaymentStatus.FAILED and not rev:
                if now - event["occurred_at"] > SETTLE_BUFFER:
                    findings.append(_finding("failed_not_reversed", request=r, event=event, amount_kobo=event["amount_kobo"],
                                             detail="The customer was refunded, but no matching credit has come back to the Monnify wallet. Send Monnify the reference."))
            elif r["status"] == BillPaymentStatus.COMPLETED and rev:
                findings.append(_finding("delivered_but_reversed", request=r, event=event, amount_kobo=event["amount_kobo"],
                                         detail="Monnify returned this vend's money, but the customer was told it succeeded. Check delivery with Monnify."))
            elif r["status"] == BillPaymentStatus.PENDING and now - r["vend_sent_at"] > timedelta(minutes=30):
                findings.append(_finding("stuck_debited", request=r, event=event, amount_kobo=event["amount_kobo"],
                                         detail="Money has left the Monnify wallet and the payment is still pending after 30 minutes."))
        elif in_cover:
            judged += 1
            if r["status"] == BillPaymentStatus.COMPLETED:
                findings.append(_finding("completed_no_debit", request=r, amount_kobo=expected_debit(r),
                                         detail="The customer got the service, but no matching debit was found on the Monnify wallet."))
    for e in debits:
        if e["id"] not in used:
            findings.append(_finding("unmatched_debit", event=e, amount_kobo=e["amount_kobo"],
                                     detail="A wallet debit that is not tied to any bill payment (a payout or withdrawal also shows here)."))

    order = {"high": 0, "medium": 1, "info": 2}
    findings.sort(key=lambda f: (order[f["severity"]], -(f["amount_kobo"] or 0)))
    counts = {k: sum(1 for f in findings if f["severity"] == k) for k in order}
    summary = {
        "requests": len(monnify), "wallet_events": len(events), "matched": matched, "judged_without_debit": judged,
        "wallet_debits_kobo": wallet_debit_total, "expected_debits_kobo": our_debit_total,
        "coverage_from": coverage[0].isoformat() if coverage else None, "coverage_to": coverage[1].isoformat() if coverage else None,
        "counts": counts, "balanced": counts["high"] == 0 and counts["medium"] == 0 and bool(coverage),
    }
    return {"findings": findings, "summary": summary,
            "matches": {str(debit_of[r["id"]][0]["id"]): (str(r["id"]), debit_of[r["id"]][1]) for r in monnify if r["id"] in debit_of}}


# ── database glue ──────────────────────────────────────────────────────────────────────────────────

def _req_dict(r: BillPaymentRequest) -> dict:
    return {"id": r.id, "status": r.status, "provider": r.provider or "monnify", "amount_kobo": r.amount_kobo,
            "vend_amount_kobo": r.vend_amount_kobo, "created_at": r.created_at, "vend_sent_at": r.vend_sent_at,
            "refs": [x for x in (r.monnify_transaction_reference, str(r.id), r.provider_reference) if x], "reference": r.monnify_transaction_reference}


def _event_dict(e: MonnifyWalletEvent) -> dict:
    return {"id": e.id, "direction": e.direction, "amount_kobo": e.amount_kobo, "reference": e.reference, "occurred_at": e.occurred_at}


async def run_reconciliation(db: AsyncSession, start: date, end: date, *, actor_id=None, save: bool = True) -> dict:
    """Reconcile [start, end] (Lagos days). Events are read a little wider so a reversal just after midnight is still seen."""
    tz = timezone(timedelta(hours=1))
    lo = datetime(start.year, start.month, start.day, tzinfo=tz)
    hi = datetime(end.year, end.month, end.day, tzinfo=tz) + timedelta(days=1)
    reqs = (await db.execute(select(BillPaymentRequest).where(BillPaymentRequest.created_at >= lo, BillPaymentRequest.created_at < hi))).scalars().all()
    events = (await db.execute(select(MonnifyWalletEvent).where(
        MonnifyWalletEvent.occurred_at >= lo - timedelta(hours=1), MonnifyWalletEvent.occurred_at < hi + REVERSAL_WINDOW))).scalars().all()
    result = reconcile([_req_dict(r) for r in reqs], [_event_dict(e) for e in events])
    acks = {a.finding_key: a for a in (await db.execute(select(BillReconAck))).scalars().all()}
    for f in result["findings"]:
        a = acks.get(f["key"])
        f["acknowledged"] = bool(a)
        f["ack_note"] = a.note if a else None
    result["summary"]["open_high"] = sum(1 for f in result["findings"] if f["severity"] == "high" and not f["acknowledged"])
    # Remember which wallet event belongs to which request, so the transaction view can show it.
    by_id = {str(e.id): e for e in events}
    for eid, (rid, how) in result["matches"].items():
        ev = by_id.get(eid)
        if ev is not None and (str(ev.matched_request_id) != rid or ev.match_kind != how):
            import uuid as _uuid
            ev.matched_request_id, ev.match_kind = _uuid.UUID(rid), how
    if save:
        db.add(BillReconRun(period_start=start, period_end=end, created_by=actor_id, summary=result["summary"], findings=result["findings"][:500]))
    await db.commit()
    return {"summary": result["summary"], "findings": result["findings"]}

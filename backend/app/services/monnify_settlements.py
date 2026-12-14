"""Monnify's own word on settlement: which payments it has paid into our Monnify wallet, and when.

Monnify posts a SETTLEMENT event each time it pays out. It lists the payments it covers (by transactionReference, which is
the reference stored on our funding_records). We record the settlement, stamp each covered funding with the time it was
paid, and the Monnify center then knows what is really still pending or late instead of guessing from the clock.

Nothing here moves money. Every database step is guarded: if the columns from migration 079 are not there yet, or anything
else goes wrong, the event is still acknowledged and the page falls back to the clock-based estimate.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

SETTLEMENT_EVENT_TYPE = "SETTLEMENT"
WAT = timezone(timedelta(hours=1))


def _kobo(v) -> int | None:
    try:
        return int((Decimal(str(v).replace(",", "").strip()) * 100).to_integral_value())
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        return None


def parse_time(v, now: datetime) -> datetime:
    """Monnify's settlementTime ("11/11/2021 02:29:00 PM") is ambiguous (month/day or day/month) and has no time zone, so it is
    only trusted when it lands within a few hours of the moment the notice arrived (Lagos time). Otherwise the arrival time is used,
    which is within seconds of the real settlement."""
    for fmt in ("%m/%d/%Y %I:%M:%S %p", "%d/%m/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            t = datetime.strptime(str(v).strip(), fmt).replace(tzinfo=WAT)
        except (ValueError, TypeError):
            continue
        if abs((t - now).total_seconds()) <= 6 * 3600:
            return t
    return now


def parse_settlement(payload: dict, now: datetime | None = None) -> dict | None:
    """The parts of a SETTLEMENT event we use, or None when it has no settlement reference."""
    now = now or datetime.now(timezone.utc)
    d = payload.get("eventData") if isinstance(payload.get("eventData"), dict) else payload
    ref = str(d.get("settlementReference") or d.get("reference") or "").strip()
    if not ref:
        return None
    refs: list[str] = []
    for t in d.get("transactions") or []:
        if isinstance(t, dict):
            r = str(t.get("transactionReference") or t.get("paymentReference") or "").strip()
            if r:
                refs.append(r)
    amount = _kobo(d.get("amount")) or 0
    return {"reference": ref[:100], "settled_at": parse_time(d.get("settlementTime"), now), "amount_kobo": amount,
            "tx_refs": refs, "count": len(refs) or int(d.get("transactionsCount") or 0)}


async def record(db: AsyncSession, payload: dict) -> dict:
    """Store one settlement and mark the fundings it covers. Safe to receive twice. Never raises."""
    s = parse_settlement(payload)
    if not s:
        logger.warning("Monnify SETTLEMENT event without a settlementReference; ignored")
        return {"recorded": False}
    try:
        async with db.begin_nested():
            ins = await db.execute(text(
                "INSERT INTO monnify_settlements (settlement_reference, settled_at, amount_kobo, transactions_count, raw) "
                "VALUES (:r, :t, :a, :n, CAST(:raw AS JSONB)) ON CONFLICT (settlement_reference) DO NOTHING"),
                {"r": s["reference"], "t": s["settled_at"], "a": s["amount_kobo"], "n": s["count"], "raw": json.dumps(payload)})
            matched = 0
            if s["tx_refs"]:
                res = await db.execute(text(
                    "UPDATE funding_records SET settled_at = :t, settlement_reference = :r "
                    "WHERE reference = ANY(:refs) AND settled_at IS NULL"),
                    {"t": s["settled_at"], "r": s["reference"], "refs": s["tx_refs"]})
                matched = res.rowcount or 0
            await db.execute(text("UPDATE monnify_settlements SET matched_count = matched_count + :m WHERE settlement_reference = :r"),
                             {"m": matched, "r": s["reference"]})
        logger.info("Monnify settlement %s: %s payments listed, %s matched", s["reference"], len(s["tx_refs"]), matched)
        return {"recorded": bool(ins.rowcount), "matched": matched}
    except Exception:  # noqa: BLE001  (e.g. migration 079 not run yet: the page keeps using the estimate)
        logger.exception("Could not record Monnify settlement %s", s["reference"])
        return {"recorded": False}


async def note_payment_method(db: AsyncSession, reference: str, payload: dict) -> None:
    """Remember how the customer paid (account transfer settles the same night, card and USSD the next working day). Never raises."""
    d = payload.get("eventData") if isinstance(payload.get("eventData"), dict) else payload
    method = str(d.get("paymentMethod") or "").strip().upper()[:40]
    if not method or not reference:
        return
    try:
        async with db.begin_nested():
            await db.execute(text("UPDATE funding_records SET payment_method = :m WHERE reference = :r AND payment_method IS NULL"),
                             {"m": method, "r": reference})
    except Exception:  # noqa: BLE001
        logger.debug("payment_method not stored for %s (migration 079 not run yet?)", reference)


async def recent(db: AsyncSession, limit: int = 8) -> list[dict]:
    """The latest settlements Monnify told us about, each with what our records say it should have been (net of Monnify's fee)."""
    try:
        async with db.begin_nested():
            rows = (await db.execute(text(
                "SELECT s.settlement_reference, s.settled_at, s.amount_kobo, s.transactions_count, "
                "COALESCE(SUM(f.gross_kobo - COALESCE(f.monnify_fee_kobo, 0)), 0), COUNT(f.reference) "
                "FROM monnify_settlements s LEFT JOIN funding_records f ON f.settlement_reference = s.settlement_reference "
                "GROUP BY s.settlement_reference, s.settled_at, s.amount_kobo, s.transactions_count "
                "ORDER BY s.settled_at DESC LIMIT :n"), {"n": limit})).all()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for ref, at, amount, listed, expected, matched in rows:
        out.append({"reference": ref, "settled_at": at.isoformat(), "amount_kobo": int(amount), "listed": int(listed), "matched": int(matched),
                    "expected_kobo": int(expected), "difference_kobo": int(amount) - int(expected)})
    return out


async def settled_info(db: AsyncSession, since: datetime) -> dict[str, tuple[datetime | None, str | None]] | None:
    """{funding reference: (when Monnify settled it, how it was paid)} for recent fundings; None when migration 079 has not been run."""
    try:
        async with db.begin_nested():
            rows = (await db.execute(text("SELECT reference, settled_at, payment_method FROM funding_records WHERE created_at >= :s"), {"s": since})).all()
    except Exception:  # noqa: BLE001
        return None
    return {r[0]: (r[1], r[2]) for r in rows}


async def tracking_since(db: AsyncSession) -> datetime | None:
    """From when Monnify settlement notices are being received. Payments made before the start of that day were settled before
    we were listening, so they can never be called late."""
    try:
        async with db.begin_nested():
            t = (await db.execute(text("SELECT MIN(settled_at) FROM monnify_settlements"))).scalar()
    except Exception:  # noqa: BLE001
        return None
    if not t:
        return None
    d = t.astimezone(WAT)
    return datetime(d.year, d.month, d.day, tzinfo=WAT)

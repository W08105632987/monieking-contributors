"""
The Monnify wallet is the single account that pays for every airtime, data and bill vend, and gets the money back when a vend
fails. Monnify has no list-my-bills endpoint, so the wallet's own activity is the source of truth for reconciling against.

Two ways in, one table (monnify_wallet_events):
  * WEBHOOK   ACCOUNT_ACTIVITY (every debit/credit) and LOW_BALANCE_ALERT, per Monnify Integration Support (Nov 2026).
  * STATEMENT a statement CSV downloaded from the dashboard (Balances > Download Statement), for history and as a fallback.

Everything is stored exactly as received (raw) next to the parsed fields, and each event is stored once however many times
Monnify resends it. Nothing here moves money.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill_center import MonnifyWalletEvent

logger = logging.getLogger(__name__)

WALLET_EVENT_TYPES = ("ACCOUNT_ACTIVITY", "LOW_BALANCE_ALERT")


def to_kobo(value) -> int | None:
    """Naira (a number or text like '1,500.50' or '₦1500') -> kobo, exactly. None when it is not a number."""
    if value is None or value == "":
        return None
    try:
        text = str(value).replace(",", "").replace("₦", "").replace("NGN", "").strip()
        return int((Decimal(text) * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        return None


def parse_time(value) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.fromisoformat(text) if fmt is None else datetime.strptime(text, fmt)
            return d if d.tzinfo else d.replace(tzinfo=timezone(timedelta(hours=1)))   # Monnify statements are Lagos time
        except ValueError:
            continue
    return None


def _direction(before: int | None, after: int | None, hint: str = "") -> str:
    if before is not None and after is not None and before != after:
        return "debit" if after < before else "credit"
    hint = (hint or "").lower()
    if re.search(r"debit|withdraw|payment for|vend", hint):
        return "debit"
    if re.search(r"credit|reversal|refund|funding|commission", hint):
        return "credit"
    return "unknown"


def _dedupe(*parts) -> str:
    return hashlib.sha256("|".join("" if p is None else str(p) for p in parts).encode()).hexdigest()


def parse_activity(payload: dict, *, source: str = "webhook") -> dict | None:
    """ACCOUNT_ACTIVITY payload -> the row to store. None when it is not a usable wallet event."""
    data = payload.get("eventData") if isinstance(payload.get("eventData"), dict) else {}
    amount = to_kobo(data.get("amount"))
    if amount is None:
        return None
    before, after = to_kobo(data.get("balanceBefore")), to_kobo(data.get("balanceAfter"))
    ref = str(data.get("reference") or data.get("transactionReference") or "")[:160] or None
    occurred = parse_time(data.get("transactionDate") or data.get("transactionTime") or data.get("createdOn"))
    return {
        "dedupe_key": _dedupe("act", ref, amount, before, after, data.get("activityType")),
        "source": source, "event_type": "ACCOUNT_ACTIVITY", "reference": ref,
        "direction": _direction(before, after, str(data.get("activityType") or "")),
        "amount_kobo": abs(amount), "balance_before_kobo": before, "balance_after_kobo": after,
        "narration": (str(data.get("narration") or data.get("description") or "")[:500] or None),
        "occurred_at": occurred or datetime.now(timezone.utc), "raw": payload,
    }


async def store_event(db: AsyncSession, row: dict) -> bool:
    """Insert once. True when this is the first time we have seen the event."""
    values = {**row, "received_at": datetime.now(timezone.utc)}
    if db.get_bind().dialect.name == "postgresql":
        res = await db.execute(pg_insert(MonnifyWalletEvent).values(**values).on_conflict_do_nothing(index_elements=["dedupe_key"]).returning(MonnifyWalletEvent.id))
        return res.first() is not None
    if (await db.execute(select(MonnifyWalletEvent.id).where(MonnifyWalletEvent.dedupe_key == row["dedupe_key"]))).first():
        return False
    db.add(MonnifyWalletEvent(**values))
    await db.flush()
    return True


async def handle_webhook(db: AsyncSession, payload: dict) -> dict:
    """Called for a signature-verified ACCOUNT_ACTIVITY / LOW_BALANCE_ALERT. Returns quickly: Monnify wants a fast 200."""
    event_type = str(payload.get("eventType") or "").upper()
    if event_type == "LOW_BALANCE_ALERT":
        data = payload.get("eventData") if isinstance(payload.get("eventData"), dict) else {}
        balance, threshold = to_kobo(data.get("walletBalance")), to_kobo(data.get("lowBalanceThreshold"))
        from app.services.alert_service import raise_alert_soon
        raise_alert_soon(
            severity="critical", category="bills_float",
            title="The Monnify wallet is low: airtime, data and bill purchases will start failing",
            detail={"balance_naira": None if balance is None else balance / 100, "threshold_naira": None if threshold is None else threshold / 100},
            dedupe_key="monnify-low-balance",
        )
        return {"stored": False, "alerted": True}
    row = parse_activity(payload)
    if row is None:
        logger.warning("[wallet-events] ACCOUNT_ACTIVITY with no usable amount; payload kept in logs only")
        return {"stored": False}
    stored = await store_event(db, row)
    await db.commit()
    return {"stored": stored}


# ── Statement CSV (fallback and history) ──────────────────────────────────────────────────────────────
# The statement's headers are not published, so each field is found by any of its likely names.
_COLS = {
    "reference": ("transactionreference", "reference", "transaction reference", "ref", "paymentreference"),
    "date": ("transactiondate", "date", "transaction date", "createdon", "created on", "posted date", "value date"),
    "before": ("balancebefore", "balance before", "opening balance"),
    "after": ("balanceafter", "balance after", "closing balance", "balance"),
    "debit": ("debit", "debit amount", "withdrawal", "amount debited"),
    "credit": ("credit", "credit amount", "deposit", "amount credited"),
    "amount": ("amount", "transaction amount"),
    "narration": ("narration", "description", "remark", "details"),
    "type": ("type", "transactiontype", "transaction type", "dr/cr"),
}


def _col_map(headers: list[str]) -> dict:
    norm = {re.sub(r"[^a-z/ ]", "", h.lower()).strip(): h for h in headers}
    found = {}
    for key, names in _COLS.items():
        for n in names:
            if n in norm:
                found[key] = norm[n]
                break
    return found


def parse_statement(text: str) -> tuple[list[dict], list[str]]:
    """CSV text -> (rows to store, human-readable problems). Never raises on a bad line: it reports it."""
    problems: list[str] = []
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if not reader.fieldnames:
        return [], ["The file has no header row."]
    cols = _col_map(list(reader.fieldnames))
    if "date" not in cols or not ({"amount", "debit", "credit"} & set(cols)):
        return [], [f"Could not find a date and an amount column. Columns seen: {', '.join(reader.fieldnames)}"]
    rows = []
    for i, line in enumerate(reader, start=2):
        get = lambda k: (line.get(cols[k]) or "").strip() if k in cols else ""
        debit, credit, amount = to_kobo(get("debit")), to_kobo(get("credit")), to_kobo(get("amount"))
        before, after = to_kobo(get("before")), to_kobo(get("after"))
        if debit:
            direction, value = "debit", debit
        elif credit:
            direction, value = "credit", credit
        elif amount is not None:
            kind = get("type")
            direction = _direction(before, after, kind + " " + get("narration")) if (before is not None or kind) else "unknown"
            value = abs(amount)
        else:
            problems.append(f"Line {i}: no amount, skipped.")
            continue
        when = parse_time(get("date"))
        if when is None:
            problems.append(f"Line {i}: unreadable date '{get('date')}', skipped.")
            continue
        ref = get("reference")[:160] or None
        rows.append({
            "dedupe_key": _dedupe("stmt", ref, value, direction, when.isoformat(), after),
            "source": "statement", "event_type": "ACCOUNT_ACTIVITY", "reference": ref, "direction": direction,
            "amount_kobo": value, "balance_before_kobo": before, "balance_after_kobo": after,
            "narration": get("narration")[:500] or None, "occurred_at": when, "raw": json.loads(json.dumps(line, default=str)),
        })
    return rows, problems


async def import_statement(db: AsyncSession, text: str) -> dict:
    rows, problems = parse_statement(text)
    new = 0
    for r in rows:
        if await store_event(db, r):
            new += 1
    await db.commit()
    return {"rows": len(rows), "new": new, "already_known": len(rows) - new, "problems": problems[:20], "problem_count": len(problems)}

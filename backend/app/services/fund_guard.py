"""Protection against money that appears in a wallet without a legitimate source.

Real money reaches a wallet in only a few ways, and each one can prove itself:
  monnify   a customer paid into their virtual account and Monnify's signed webhook told us
  director  a signed-in director funded the wallet by hand (PIN checked, written to the audit trail)
  system    an internal move the app itself makes (commission moved to wallet, cooperative payout)
Anything else that adds "wallet funding" is, by definition, not one of those: a script, a bug, or someone writing to the database directly.

Two guards:
  1. INLINE (instant): every legitimate path declares itself with `funding_authority(...)`. A funding credit made without that
     declaration is flagged the moment it happens.
  2. WATCHER (every minute): finds funding credits with no proof (no funding record from the webhook, no director audit line, not an internal
     move) and wallets whose balance no longer matches their own ledger (a sign someone changed it behind the app's back).

What a flag does depends on the mode a director chooses on the Alerts page:
  off     nothing
  alert   (the starting mode) raises a critical alert naming the wallet and the amount, and changes nothing
  freeze  the same, and freezes the wallet at once with a reason, tells the customer to contact support, and writes the audit trail
In every mode the money is NOT deleted: a frozen wallet can be inspected and fixed by a director, who unfreezes it with one tap.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("monieking.fund_guard")

MODE_KEY = "fund_guard_mode"
MODES = ("off", "alert", "freeze")
FROZEN_REASON = "suspicious_funding"
CUSTOMER_MESSAGE = "Your account is frozen due to suspicious events. Please contact support."

_authority: ContextVar[str | None] = ContextVar("funding_authority", default=None)


@contextmanager
def funding_authority(kind: str):
    """Wrap the credit call of a legitimate funding path: `with funding_authority("monnify"): await credit_wallet(...)`."""
    token = _authority.set(kind)
    try:
        yield
    finally:
        _authority.reset(token)


def authority() -> str | None:
    return _authority.get()


async def mode(db: AsyncSession) -> str:
    from app.services.settings_service import get_config_value
    try:
        m = await get_config_value(db, MODE_KEY, "alert")
    except Exception:  # noqa: BLE001
        return "alert"
    return m if m in MODES else "alert"


async def _flag(db: AsyncSession, *, wallet_id, owner_id, amount_kobo: int | None, why: str, reference: str | None, freeze_allowed: bool = True) -> str:
    """Raise the alert and, in freeze mode, freeze the wallet. Never raises: a guard must not break the request that triggered it."""
    from app.services.alert_service import raise_alert
    try:
        m = await mode(db)
        if m == "off":
            return "off"
        froze = False
        if m == "freeze" and freeze_allowed:
            res = await db.execute(text("UPDATE wallets SET is_frozen = TRUE, frozen_reason = :r, frozen_at = now(), frozen_by_system = TRUE WHERE id = :w AND is_frozen = FALSE"),
                                   {"r": FROZEN_REASON, "w": wallet_id})
            froze = bool(res.rowcount)
            if froze:
                await _after_freeze(db, owner_id, why, amount_kobo, reference)
        await raise_alert(severity="critical", category="fraud",
                          title=("Wallet FROZEN: " if froze else "Suspicious funding: ") + why,
                          detail={"wallet_id": str(wallet_id), "customer_id": str(owner_id), "amount_kobo": amount_kobo, "reference": reference, "mode": m, "frozen": froze, "why": why},
                          dedupe_key=f"fund-guard:{wallet_id}")
        return "frozen" if froze else "alerted"
    except Exception:  # noqa: BLE001
        logger.exception("fund guard could not flag wallet %s", wallet_id)
        return "error"


async def _after_freeze(db: AsyncSession, owner_id, why: str, amount_kobo, reference) -> None:
    """The trail and the customer's notice. Written in the same transaction as the freeze."""
    from app.models.notification import NotificationType
    from app.services.notification_service import send_notification
    from app.utils.audit import log_action
    try:
        await log_action(db, actor_id=owner_id, action="wallet.auto_frozen", entity_type="wallet", entity_id=str(owner_id),
                         new_value={"why": why, "amount_kobo": amount_kobo, "reference": reference})
        await send_notification(db, user_id=owner_id, title="Your account is frozen", body=CUSTOMER_MESSAGE, type=NotificationType.INFO)
    except Exception:  # noqa: BLE001
        logger.warning("could not write the freeze trail", exc_info=True)


async def unproven_credit(db: AsyncSession, wallet, amount_kobo: int, reference: str, initiated_by) -> None:
    """INLINE guard, called by credit_wallet for a funding credit made with no declared source."""
    logger.warning("funding credit without a declared source: wallet=%s ref=%s amount=%s", wallet.id, reference, amount_kobo)
    await _flag(db, wallet_id=wallet.id, owner_id=wallet.owner_id, amount_kobo=amount_kobo,
                why=f"₦{amount_kobo / 100:,.2f} was added as wallet funding with no payment notice and no director behind it", reference=reference)


# ── the watcher ─────────────────────────────────────────────────────────
UNPROVEN_SQL = """
SELECT t.reference, t.amount_kobo, w.id AS wallet_id, w.owner_id
FROM wallet_transactions t JOIN wallets w ON w.id = t.wallet_id
WHERE t.category = 'wallet_funding' AND t.type = 'credit' AND t.created_at >= now() - interval '25 minutes' AND w.is_frozen = FALSE
  AND NOT EXISTS (SELECT 1 FROM funding_records f WHERE f.reference = t.reference)
  AND NOT EXISTS (SELECT 1 FROM payment_webhooks p WHERE p.transaction_reference = t.reference)
  AND t.reference NOT LIKE 'coop:%' AND t.reference NOT LIKE 'commission-to-wallet:%'
  AND NOT (t.reference LIKE 'MANUAL-%' AND EXISTS (SELECT 1 FROM audit_logs a WHERE a.action = 'wallet.manual_funding' AND a.new_value ->> 'reference' = t.reference))
"""

# Tamper check, by comparison with the last look. The app writes a wallet's balance and its ledger line in ONE transaction, so a balance that
# moved while the latest ledger line stayed the same was changed behind the app's back (a script with database access, a hand edit).
# Older wallets whose balance never matched their ledger are ignored: only a CHANGE since the last check counts.
LATEST = "JOIN LATERAL (SELECT balance_after_kobo FROM wallet_transactions WHERE wallet_id = w.id ORDER BY created_at DESC, id DESC LIMIT 1) l ON TRUE"
BASELINE_SQL = f"""
INSERT INTO wallet_balance_watch (wallet_id, balance_kobo, ledger_kobo)
SELECT w.id, w.balance_kobo, COALESCE(l.balance_after_kobo, 0) FROM wallets w
LEFT JOIN LATERAL (SELECT balance_after_kobo FROM wallet_transactions WHERE wallet_id = w.id ORDER BY created_at DESC, id DESC LIMIT 1) l ON TRUE
WHERE NOT EXISTS (SELECT 1 FROM wallet_balance_watch s WHERE s.wallet_id = w.id)
ON CONFLICT (wallet_id) DO NOTHING
"""
TAMPER_SQL = f"""
SELECT w.id AS wallet_id, w.owner_id, w.balance_kobo, s.balance_kobo AS was
FROM wallets w JOIN wallet_balance_watch s ON s.wallet_id = w.id {LATEST}
WHERE w.balance_kobo <> s.balance_kobo AND l.balance_after_kobo = s.ledger_kobo AND w.is_frozen = FALSE
"""
REFRESH_SQL = f"""
UPDATE wallet_balance_watch s SET balance_kobo = w.balance_kobo, ledger_kobo = COALESCE(l.balance_after_kobo, 0), checked_at = now()
FROM wallets w LEFT JOIN LATERAL (SELECT balance_after_kobo FROM wallet_transactions WHERE wallet_id = w.id ORDER BY created_at DESC, id DESC LIMIT 1) l ON TRUE
WHERE s.wallet_id = w.id AND (s.balance_kobo <> w.balance_kobo OR s.ledger_kobo <> COALESCE(l.balance_after_kobo, 0))
"""


async def scan(db: AsyncSession) -> dict:
    """Run both checks. Safe to run every minute: each wallet is flagged once (it is frozen, or the alert de-duplicates)."""
    if await mode(db) == "off":
        return {"mode": "off"}
    out = {"unproven": 0, "tampered": 0}
    try:
        for ref, amount, wid, owner in (await db.execute(text(UNPROVEN_SQL))).all():
            await _flag(db, wallet_id=wid, owner_id=owner, amount_kobo=int(amount), reference=ref,
                        why=f"₦{int(amount) / 100:,.2f} in wallet funding has no matching payment notice or director record")
            out["unproven"] += 1
        await db.execute(text(BASELINE_SQL))
        for wid, owner, bal, was in (await db.execute(text(TAMPER_SQL))).all():
            await _flag(db, wallet_id=wid, owner_id=owner, amount_kobo=int(bal) - int(was), reference=None,
                        why=f"the wallet balance changed from ₦{int(was) / 100:,.2f} to ₦{int(bal) / 100:,.2f} without any record in its history. It was changed outside the app")
            out["tampered"] += 1
        await db.execute(text(REFRESH_SQL))
        await db.commit()
    except Exception:  # noqa: BLE001 -- e.g. a table missing on an old database: the watcher must never crash the worker
        logger.exception("fund guard scan failed")
        await db.rollback()
    return out

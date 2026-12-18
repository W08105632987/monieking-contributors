"""Cooperative text alerts: a switch of its own, separate from the card contribution alerts.

Who pays, and how:
  * a member who has never signed in on their own (an officer-managed customer with no phone yet): the fee piles up on
    coop_members.sms_accrued_kobo and is taken off their next payout (see service._take_sms);
  * everyone else: the fee comes straight out of their own wallet, the same way card SMS fees do (it may dip slightly
    below zero and is cleared by the next funding).
The fee is charged only after the provider accepted the message. Nothing here may ever break the money action that triggered it.
"""
from __future__ import annotations

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.coop.models import CoopMember
from app.models.user import User

log = logging.getLogger(__name__)

PREFIX = "MonieKing Coop: "
MAX_CHARS = 160   # one GSM-7 segment, so one fee


def pays_from_wallet(user: User) -> bool:
    """True once the person has signed in on their own device. Until then an officer manages them and the fee is accrued."""
    managed = bool(user.is_manual_customer or user.managing_officer_id)
    return not managed or int(user.self_login_count or 0) >= 1


def short(body: str) -> str:
    from app.services.sms_service import compact
    text = compact(PREFIX + " ".join((body or "").split()))
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 3].rstrip() + "..."


async def terms(db: AsyncSession, user: User) -> dict:
    """What turning the alerts on costs, in plain words, for the screen that asks the person to agree."""
    from app.services.sms_service import get_fee_kobo
    fee = await get_fee_kobo(db)
    wallet = pays_from_wallet(user)
    return {
        "fee_kobo": fee,
        "pays_from": "wallet" if wallet else "payout",
        "text": (f"Each cooperative text costs {fee / 100:,.2f} naira. It is taken straight from your wallet each time a text is sent. You can switch it off any time."
                 if wallet else
                 f"Each cooperative text costs {fee / 100:,.2f} naira. MonieKing adds them up and takes the total off the money before it is paid out to the customer, "
                 "and the customer sees the amount on the payout. The customer can switch it off any time."),
    }


async def send(db: AsyncSession, m: CoopMember, body: str) -> dict:
    """Text the member about their cooperative. Sends only if they switched it on. Never raises."""
    out = {"sent": False, "charged_kobo": 0}
    try:
        if not m.coop_sms_enabled:
            return out
        user = await db.get(User, m.user_id)
        if not (user and user.phone_number):
            return out
        from app.integrations.termii import send_sms
        from app.services.sms_service import count_segments, get_fee_kobo
        text = short(body)
        segs = max(count_segments(text)["segments"], 1)
        if not await send_sms(user.phone_number, text):
            return out
        out["sent"] = True
        fee = (await get_fee_kobo(db)) * segs
        if fee <= 0:
            return out
        if pays_from_wallet(user):
            from app.models.wallet import TxCategory
            from app.services.wallet_service import debit_wallet, get_or_create_wallet
            wallet = await get_or_create_wallet(db, user.id)
            await debit_wallet(db, wallet=wallet, amount_kobo=fee, category=TxCategory.SMS_FEE,
                               reference=f"SMS-{uuid.uuid4().hex[:16]}", description=f"Cooperative text alert ({segs} SMS)",
                               initiated_by=user.id, allow_negative=True, related_entity_type="sms_fee")
        else:
            m.sms_accrued_kobo = int(m.sms_accrued_kobo or 0) + fee
            await db.flush()
        out["charged_kobo"] = fee
    except Exception as e:   # noqa: BLE001
        log.warning("coop sms failed for member %s: %s", getattr(m, "id", None), e)
    return out

"""Bank accounts money can be paid to.

Every account is verified before use: the bank lookup supplies the name (never the person), a finance officer reviews it, mismatched or
officer-held accounts need a second approver, and a new or changed account waits (48 hours by default) before it can receive anything.
During the wait every other officer is told and can object."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.coop.bank import names_match
from app.groups import ledger, logic, service, staff
from app.groups.errors import GroupError
from app.groups.models import MgBeneficiary, MgGroup, MgMember
from app.groups.notify import tell
from app.groups.settings_store import Rules
from app.models.user import User

LIVE_STATUSES = ("pending_review", "pending_second_approval", "cooling", "active")


async def _resolve(account_number: str, bank_code: str, resolver=None) -> str:
    if resolver is None:
        from app.integrations.monnify import get_payment_provider
        resolver = get_payment_provider().resolve_account_name
    try:
        return await resolver(account_number, bank_code)
    except ValueError as e:
        raise GroupError(str(e))
    except Exception:
        raise GroupError("Could not verify this account right now. Please try again.", 502, "bank_lookup_failed")


def as_dict(b: MgBeneficiary, *, full: bool = False) -> dict:
    out = {"id": str(b.id), "kind": b.kind, "bank_name": b.bank_name, "account_name": b.account_name, "account_masked": logic.mask_account(b.account_number),
           "name_match": b.name_match, "status": b.status, "usable_after": b.usable_after.isoformat() if b.usable_after else None, "review_note": b.review_note}
    if full:
        out.update({"account_number": b.account_number, "bank_code": b.bank_code, "documents": b.documents, "owner_user_id": str(b.owner_user_id) if b.owner_user_id else None,
                    "submitted_by": str(b.submitted_by), "verified_by": str(b.verified_by) if b.verified_by else None})
    return out


async def refresh(db: AsyncSession, b: MgBeneficiary, now: datetime | None = None) -> MgBeneficiary:
    """An account whose waiting period is over becomes usable."""
    now = now or datetime.now(timezone.utc)
    if b.status == "cooling" and b.usable_after is not None and b.usable_after <= now:
        b.status = "active"
        await db.flush()
    return b


async def submit(db: AsyncSession, rules: Rules, actor, group: MgGroup, data: dict, resolver=None) -> MgBeneficiary:
    kind = data.get("kind")
    if kind not in ("group_account", "officer_account", "member_account"):
        raise GroupError("Choose group account, officer account or member account")
    acct = re.sub(r"\D", "", data.get("account_number") or "")
    if len(acct) != 10:
        raise GroupError("An account number has 10 digits")
    bank_code, bank_name = (data.get("bank_code") or "").strip(), (data.get("bank_name") or "").strip()
    if not bank_code or not bank_name:
        raise GroupError("Choose a bank")
    owner_id = None
    if kind == "member_account":
        owner_id = actor.id                         # a member can only register their own account, for refunds and exit payments
        if await service.get_member(db, group.id, actor.id) is None:
            raise GroupError("You are not a member of this group", 403)
    else:
        m = await service.require_member(db, group.id, actor, service.OFFICER_ROLES)
        if kind == "officer_account":
            owner_id = data.get("owner_user_id") or actor.id
            om = await service.get_member(db, group.id, owner_id)
            if om is None or om.role not in service.OFFICER_ROLES:
                raise GroupError("An officer account must belong to the group's admin or one of its officers", 400)
    docs = [str(d)[:500] for d in (data.get("documents") or []) if d][:10]   # bounded: references only, never file bodies
    if kind == "officer_account" and not docs:
        raise GroupError("An account in an officer's name needs supporting documents: the group's resolution or minutes, the holder's ID and bank confirmation", 400, "documents_needed")
    dup = (await db.execute(select(MgBeneficiary.id).where(MgBeneficiary.group_id == group.id, MgBeneficiary.bank_code == bank_code,
                                                          MgBeneficiary.account_number == acct, MgBeneficiary.status.in_(LIVE_STATUSES)))).first()
    if dup:
        raise GroupError("That account is already registered for this group", 409, "duplicate_account")
    name = await _resolve(acct, bank_code, resolver)       # the name always comes from the bank
    if kind == "group_account":
        ok = names_match(name, group.name)
    else:
        owner = await db.get(User, owner_id)
        ok = names_match(name, owner.full_name)
    current = (await db.execute(select(MgBeneficiary).where(MgBeneficiary.group_id == group.id, MgBeneficiary.kind != "member_account",
                                                            MgBeneficiary.status.in_(("active", "cooling"))))).scalars().first() if kind != "member_account" else None
    b = MgBeneficiary(group_id=group.id, kind=kind, owner_user_id=owner_id, bank_code=bank_code, bank_name=bank_name, account_number=acct, account_name=name,
                      name_match=ok, status="pending_review", documents=docs, submitted_by=actor.id, replaces_id=current.id if current else None)
    db.add(b)
    await ledger.audit(db, group.id, "beneficiary_submitted", actor.id, {"kind": kind, "account": acct[-4:], "name_match": ok, "replaces": str(current.id) if current else None})
    await db.flush()
    officers = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == group.id, MgMember.role.in_(service.OFFICER_ROLES), MgMember.status == "active"))).scalars().all()
    if kind != "member_account":
        await tell(db, [u for u in officers if u != actor.id], "A payout account was submitted",
                   f"A {'new' if current is None else 'replacement'} payout account ending {acct[-4:]} was submitted for {group.name}. If this was not agreed, object now.", group_id=group.id)
    return b


def needs_second(b: MgBeneficiary) -> bool:
    return b.kind == "officer_account" or not b.name_match


async def review(db: AsyncSession, rules: Rules, reviewer, b: MgBeneficiary, approve: bool, note: str | None) -> MgBeneficiary:
    """First-level check by a finance officer."""
    await staff.require_any(db, reviewer, {"finance_officer"}, "verify bank accounts")
    if b.status != "pending_review":
        raise GroupError("This account is not waiting for a first check", 409)
    if not approve:
        if not (note or "").strip():
            raise GroupError("Give a reason for rejecting the account")
        b.status, b.review_note, b.verified_by = "rejected", note.strip(), reviewer.id
        await ledger.audit(db, b.group_id, "beneficiary_rejected", reviewer.id, {"id": str(b.id), "note": note})
        return b
    b.verified_by, b.review_note = reviewer.id, (note or None)
    if needs_second(b):
        b.status = "pending_second_approval"
    else:
        _start_wait(rules, b)
    await ledger.audit(db, b.group_id, "beneficiary_verified", reviewer.id, {"id": str(b.id), "second_needed": needs_second(b)})
    await db.flush()
    return b


async def second_approval(db: AsyncSession, rules: Rules, approver, b: MgBeneficiary, approve: bool, note: str | None) -> MgBeneficiary:
    """Second-level approval for officer-held, mismatched or otherwise exceptional accounts."""
    await staff.require_any(db, approver, {"finance_supervisor", "risk_officer"}, "give second-level approval")
    if b.status != "pending_second_approval":
        raise GroupError("This account is not waiting for a second approval", 409)
    if approver.id == b.verified_by:
        raise GroupError("A different person must give the second approval", 403, "same_person")
    if not approve:
        if not (note or "").strip():
            raise GroupError("Give a reason for rejecting the account")
        b.status, b.review_note, b.second_approved_by = "rejected", note.strip(), approver.id
        await ledger.audit(db, b.group_id, "beneficiary_rejected", approver.id, {"id": str(b.id), "note": note})
        return b
    b.second_approved_by = approver.id
    _start_wait(rules, b)
    await ledger.audit(db, b.group_id, "beneficiary_second_approved", approver.id, {"id": str(b.id)})
    await db.flush()
    return b


def _start_wait(rules: Rules, b: MgBeneficiary) -> None:
    hours = rules.get("beneficiary_wait_hours")
    b.usable_after = rules.now() + timedelta(hours=hours)
    b.status = "cooling" if hours > 0 else "active"


async def object_to(db: AsyncSession, actor, group: MgGroup, b: MgBeneficiary, reason: str) -> MgBeneficiary:
    """Any officer other than the person who submitted an account can stop it while it is being checked or waiting."""
    m = await service.require_member(db, group.id, actor, service.OFFICER_ROLES)
    if b.group_id != group.id or b.kind == "member_account":
        raise GroupError("Account not found", 404)
    if b.submitted_by == actor.id:
        raise GroupError("Use cancel for your own submission", 400)
    if b.status not in ("pending_review", "pending_second_approval", "cooling"):
        raise GroupError("This account can no longer be objected to", 409)
    if not (reason or "").strip():
        raise GroupError("Say why you object")
    b.status, b.review_note = "rejected", f"Objection by an officer: {reason.strip()}"
    await ledger.audit(db, group.id, "beneficiary_objected", actor.id, {"id": str(b.id), "reason": reason})
    await db.flush()
    return b


async def usable(db: AsyncSession, b: MgBeneficiary | None, group_id) -> MgBeneficiary:
    """The account a withdrawal may use: right group, verified, past its waiting period."""
    if b is None or b.group_id != group_id:
        raise GroupError("Choose one of the group's verified payout accounts", 400, "no_beneficiary")
    await refresh(db, b)
    if b.status == "cooling":
        raise GroupError("This account is still in its security waiting period and cannot receive money yet", 409, "beneficiary_cooling",
                         {"usable_after": b.usable_after.isoformat() if b.usable_after else None})
    if b.status != "active":
        raise GroupError("This payout account has not been verified yet", 409, "beneficiary_unverified")
    return b


async def for_group(db: AsyncSession, group_id, *, include_member: bool = False) -> list[MgBeneficiary]:
    q = select(MgBeneficiary).where(MgBeneficiary.group_id == group_id).order_by(MgBeneficiary.created_at.desc())
    if not include_member:
        q = q.where(MgBeneficiary.kind != "member_account")
    rows = (await db.execute(q)).scalars().all()
    for b in rows:
        await refresh(db, b)
    return rows

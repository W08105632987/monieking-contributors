"""The withdrawal workflow (also refunds, member exits, closure payouts and rotation payouts).

  1 a group officer requests            -> pending_group_approval
  2 other officers approve              -> awaiting_monieking_approval  (or approved, when management uses claim-only)
  3 director(s) approve                 -> approved
  4 a director claims it                -> processing                   (only one director can hold a claim)
  5 OUTSIDE THE APP: one director starts the bank transfer, another approves it in the Cooperative's banking channel
  6 the claiming director records it    -> paid_awaiting_confirmation   (reference, details and receipt are compulsory)
  7 the group confirms receipt, or disputes it -> confirmed | disputed
The application never moves real bank money and never assumes it moved because something was approved or claimed.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups import beneficiaries, ledger, logic, payments, service, staff
from app.groups.errors import GroupError
from app.groups.models import (MgBeneficiary, MgDispute, MgGroup, MgLimitException, MgMember, MgReassignment, MgWithdrawal,
                               MgWithdrawalApproval, MgWithdrawalEvent, MgFreeze, MgJournal)
from app.groups.notify import tell
from app.groups.settings_store import Rules
from app.models.notification import NotificationType
from app.models.user import User

PLATFORM_ERROR_CODES = ("platform_error", "duplicate_payment", "cap_overflow")
KIND_ENTRY = {"withdrawal": "withdrawal", "refund": "refund", "exit": "exit", "closure": "distribution", "rotation": "rotation"}
TERMINAL = ("rejected", "cancelled")


# ── helpers ────────────────────────────────────────────────────────────────────────────────────────
async def get(db: AsyncSession, wid, lock: bool = False) -> MgWithdrawal:
    q = select(MgWithdrawal).where(MgWithdrawal.id == wid)
    if lock:
        q = q.with_for_update()
    w = (await db.execute(q)).scalar_one_or_none()
    if w is None:
        raise GroupError("Withdrawal not found", 404, "not_found")
    return w


async def _event(db: AsyncSession, w: MgWithdrawal, action: str, actor_id=None, data: dict | None = None) -> None:
    db.add(MgWithdrawalEvent(withdrawal_id=w.id, action=action, actor_id=actor_id, data=data or {}))
    w.updated_at = datetime.now(timezone.utc)


def _move(w: MgWithdrawal, to: str) -> None:
    if not logic.can_move(w.status, to):
        raise GroupError(f"That cannot be done while the request is '{w.status.replace('_', ' ')}'", 409, "bad_state")
    w.status = to


async def _open_freeze(db: AsyncSession, group_id) -> MgFreeze | None:
    return (await db.execute(select(MgFreeze).where(MgFreeze.group_id == group_id, MgFreeze.lifted_at.is_(None)))).scalar_one_or_none()


async def _member_ids(db: AsyncSession, group_id) -> list:
    return list((await db.execute(select(MgMember.user_id).where(MgMember.group_id == group_id, MgMember.status.in_(("active", "suspended"))))).scalars().all())


async def _officer_ids(db: AsyncSession, group_id) -> list:
    return list((await db.execute(select(MgMember.user_id).where(MgMember.group_id == group_id, MgMember.role.in_(service.OFFICER_ROLES), MgMember.status == "active"))).scalars().all())


async def _is_group_member(db: AsyncSession, group_id, user_id) -> bool:
    return await service.get_member(db, group_id, user_id) is not None


def _new_ref() -> str:
    return "MGW-" + secrets.token_hex(4).upper()


def as_dict(w: MgWithdrawal, *, beneficiary: MgBeneficiary | None = None) -> dict:
    return {"id": str(w.id), "ref_no": w.ref_no, "group_id": str(w.group_id), "kind": w.kind, "status": w.status,
            "amount_kobo": w.amount_kobo, "fee_bps": w.fee_bps, "fee_kobo": w.fee_kobo, "net_kobo": w.net_kobo, "purpose": w.purpose, "destination": w.destination,
            "beneficiary": beneficiaries.as_dict(beneficiary) if beneficiary else None, "calc": w.calc, "requested_by": str(w.requested_by),
            "member_user_id": str(w.member_user_id) if w.member_user_id else None, "group_approvals_required": w.group_approvals_required,
            "directors_required": w.directors_required, "exception_status": w.exception_status, "claimed_by": str(w.claimed_by) if w.claimed_by else None,
            "claimed_at": w.claimed_at.isoformat() if w.claimed_at else None, "transfer_initiator_id": str(w.transfer_initiator_id) if w.transfer_initiator_id else None,
            "transfer_approver_id": str(w.transfer_approver_id) if w.transfer_approver_id else None, "paid_at": w.paid_at.isoformat() if w.paid_at else None,
            "bank_reference": w.bank_reference, "payment_details": w.payment_details, "has_proof": bool(w.proof_ref),
            "confirmed_by": str(w.confirmed_by) if w.confirmed_by else None, "confirmed_at": w.confirmed_at.isoformat() if w.confirmed_at else None,
            "closed_reason": w.closed_reason, "is_test": w.is_test, "round": w.round, "created_at": w.created_at.isoformat()}


async def day_total(db: AsyncSession, rules: Rules, group_id, day: datetime, exclude_id=None) -> int:
    start = day.replace(hour=0, minute=0, second=0, microsecond=0)
    q = select(func.coalesce(func.sum(MgWithdrawal.amount_kobo), 0)).where(MgWithdrawal.created_at >= start, MgWithdrawal.created_at < start + timedelta(days=1),
                                                                            MgWithdrawal.status.notin_(TERMINAL))
    if rules.get("daily_limit_scope") == "group":
        q = q.where(MgWithdrawal.group_id == group_id)
    if exclude_id:
        q = q.where(MgWithdrawal.id != exclude_id)
    return int((await db.execute(q)).scalar_one())


def fee_split(rules: Rules, kind: str, amount: int, reason_code: str | None) -> dict:
    exempt = bool(rules.get("fee_exempt_platform_error_refunds")) and kind == "refund" and reason_code in PLATFORM_ERROR_CODES
    return logic.withdrawal_split(amount, rules.get("withdrawal_fee_bps"), exempt)


def _directors_needed(rules: Rules, kind: str, amount: int) -> int:
    return logic.directors_needed(mode=rules.get("director_approval_mode"), kind=kind, amount=amount, threshold=rules.get("director_threshold_kobo"),
                                  below=rules.get("directors_up_to_threshold"), above=rules.get("directors_above_threshold"), refund_n=rules.get("refund_directors_required"))


async def preview(db: AsyncSession, rules: Rules, group: MgGroup, kind: str, amount: int, reason_code: str | None = None) -> dict:
    s = fee_split(rules, kind, amount, reason_code)
    avail = await ledger.available(db, group.id)
    already = await day_total(db, rules, group.id, datetime.now(timezone.utc)) if rules.daily_limit_active() else 0
    return {**s, "available_kobo": avail, "enough_funds": amount <= avail, "directors_required": _directors_needed(rules, kind, amount),
            "group_approvals_required": rules.get("group_approvals_required"),
            "needs_limit_exception": rules.daily_limit_active() and logic.needs_exception(already, amount, rules.get("daily_withdrawal_limit_kobo")),
            "daily_limit_kobo": rules.get("daily_withdrawal_limit_kobo"), "withdrawn_today_kobo": already}


# ── 1. request ─────────────────────────────────────────────────────────────────────────────────────
async def request_withdrawal(db: AsyncSession, rules: Rules, user, group_id, *, amount_kobo: int, purpose: str, beneficiary_id, supporting: list | None = None,
                             auth=None, idempotency_key: str | None = None) -> dict:
    async def run() -> dict:
        return await _request(db, rules, user, group_id, kind="withdrawal", amount=amount_kobo, purpose=purpose, beneficiary_id=beneficiary_id,
                              supporting=supporting or [], auth=auth, idem=idempotency_key)
    return await payments.idempotent(db, user, idempotency_key, f"withdraw:{group_id}:{amount_kobo}:{beneficiary_id}", run)


async def _request(db: AsyncSession, rules: Rules, user, group_id, *, kind: str, amount: int, purpose: str, beneficiary_id, supporting: list, auth, idem,
                   member_user_id=None, destination: str = "bank", calc: dict | None = None, reason_code: str | None = None, skip_step_up: bool = False,
                   fee_amount: int | None = None) -> dict:
    service.feature_open(rules)
    g = await service.get_group(db, group_id, lock=True)
    if kind == "withdrawal" and g.status != "active":
        raise GroupError("Withdrawals can only be requested from an active group", 409, "group_not_active")
    if g.status in ("draft", "closed"):
        raise GroupError("This group cannot take requests right now", 409, "group_not_active")
    if await _open_freeze(db, g.id) is not None:
        raise GroupError("This group is temporarily frozen while MonieKing looks into a concern. Withdrawals are paused.", 423, "group_frozen")
    m = await service.require_member(db, g.id, user)
    if kind in ("withdrawal", "closure") and m.role not in service.OFFICER_ROLES:
        raise GroupError("Only a group admin or officer can request a withdrawal", 403, "wrong_role")
    if not g.is_test and not rules.live:
        raise GroupError("Real-money payments are switched off at the moment", 409, "live_off")
    if not isinstance(amount, int) or amount <= 0:
        raise GroupError("Enter an amount greater than zero")
    purpose = (purpose or "").strip()
    if len(purpose) < 3:
        raise GroupError("Say what the money is for")
    if not skip_step_up:
        await payments.step_up(db, rules, user, auth, secret="password")

    avail = await ledger.available(db, g.id)
    if amount > avail:
        raise GroupError(f"The group only has {logic.naira(avail)} available (money already promised to other requests is held back)", 409, "insufficient_group_funds", {"available_kobo": avail})

    ben = None
    if destination == "bank":
        ben = await db.get(MgBeneficiary, beneficiary_id) if beneficiary_id else None
        if kind in ("exit", "refund", "closure") and ben is None:
            pass                                                   # a member's account can be attached later (closure payouts are created before members pick one)
        else:
            ben = await beneficiaries.usable(db, ben, g.id)
            if kind == "withdrawal" and ben.kind == "member_account":
                raise GroupError("Group withdrawals go to the group's approved payout account", 400, "bad_beneficiary")
            if kind in ("exit", "refund", "closure") and ben.kind != "member_account":
                raise GroupError("Refunds and exit payments go to the member's own verified account", 400, "bad_beneficiary")
            if kind in ("exit", "refund", "closure") and ben.owner_user_id != member_user_id:
                raise GroupError("That account does not belong to this member", 400, "bad_beneficiary")

    now = datetime.now(timezone.utc)
    if kind == "withdrawal":
        paid_before = (await db.execute(select(MgWithdrawal.id).where(MgWithdrawal.group_id == g.id, MgWithdrawal.kind == "withdrawal",
                                                                       MgWithdrawal.status.in_(("paid_awaiting_confirmation", "confirmed"))).limit(1))).first()
        if paid_before is None:
            first = g.first_contribution_at
            wait = timedelta(days=rules.get("first_withdrawal_wait_days"))
            if first is None or now < first + wait:
                until = (first + wait).date().isoformat() if first else None
                raise GroupError("This group's first withdrawal can only be requested " + (f"from {until}." if until else "after its first payment, once the waiting period is over."), 409, "first_withdrawal_wait", {"until": until})
        hours = rules.get("split_guard_hours")
        if hours and ben is not None:
            dup = (await db.execute(select(MgWithdrawal.id).where(MgWithdrawal.group_id == g.id, MgWithdrawal.beneficiary_id == ben.id, MgWithdrawal.status.notin_(TERMINAL),
                                                                   MgWithdrawal.created_at > now - timedelta(hours=hours)).limit(1))).first()
            if dup:
                raise GroupError(f"Another request to this account was made in the last {hours} hours. A payout cannot be split into several requests.", 409, "possible_split")

    split = fee_split(rules, kind, fee_amount if fee_amount is not None else amount, reason_code) if fee_amount is None else logic.withdrawal_split(amount, rules.get("withdrawal_fee_bps"))
    w = MgWithdrawal(ref_no=_new_ref(), group_id=g.id, kind=kind, status="pending_group_approval", amount_kobo=amount, fee_bps=split["fee_bps"], fee_kobo=split["fee_kobo"],
                     net_kobo=split["net_kobo"], purpose=purpose[:300], destination=destination, beneficiary_id=ben.id if ben else None, member_user_id=member_user_id,
                     reason_code=reason_code, calc={**(calc or {}), **split}, supporting=[str(s) for s in supporting][:10], requested_by=user.id,
                     group_approvals_required=rules.get("group_approvals_required"), directors_required=_directors_needed(rules, kind, amount),
                     is_test=g.is_test, idempotency_key=(idem or None) and idem.strip()[:120])
    db.add(w)
    await db.flush()
    if rules.daily_limit_active() and logic.needs_exception(await day_total(db, rules, g.id, now, exclude_id=w.id), amount, rules.get("daily_withdrawal_limit_kobo")):
        db.add(MgLimitException(withdrawal_id=w.id, limit_kobo=rules.get("daily_withdrawal_limit_kobo"), total_requested_kobo=await day_total(db, rules, g.id, now)))
        w.exception_status = "pending"
        await ledger.audit(db, g.id, "limit_exception_needed", user.id, {"withdrawal": w.ref_no})
    await _event(db, w, "requested", user.id, {"amount_kobo": amount, "kind": kind, "exception": w.exception_status})
    await ledger.audit(db, g.id, f"{kind}_requested", user.id, {"ref_no": w.ref_no, "amount_kobo": amount})
    await db.flush()
    await tell(db, [u for u in await _officer_ids(db, g.id) if u != user.id], "A withdrawal needs your approval",
               f"{logic.naira(amount)} was requested from {g.name} for: {purpose[:80]}.", group_id=g.id, kind=NotificationType.WARNING)
    await tell(db, [u for u in await _member_ids(db, g.id) if u not in await _officer_ids(db, g.id)], "A withdrawal was requested",
               f"A {logic.naira(amount)} {kind} was requested from {g.name}.", group_id=g.id)
    return as_dict(w, beneficiary=ben)


async def edit_request(db: AsyncSession, rules: Rules, user, wid, *, amount_kobo: int | None = None, purpose: str | None = None, beneficiary_id=None, auth=None) -> dict:
    """A modified request goes through the whole approval process again."""
    w = await get(db, wid, lock=True)
    if w.requested_by != user.id or w.status != "pending_group_approval" or w.kind != "withdrawal":
        raise GroupError("Only the person who made the request can edit it, and only before approvals finish", 403, "cannot_edit")
    await payments.step_up(db, rules, user, auth, secret="password")
    g = await service.get_group(db, w.group_id)
    if amount_kobo is not None:
        avail = await ledger.available(db, g.id) + w.amount_kobo
        if amount_kobo <= 0 or amount_kobo > avail:
            raise GroupError("That amount is not available in the group", 409, "insufficient_group_funds")
        s = fee_split(rules, w.kind, amount_kobo, w.reason_code)
        w.amount_kobo, w.fee_bps, w.fee_kobo, w.net_kobo, w.calc = amount_kobo, s["fee_bps"], s["fee_kobo"], s["net_kobo"], {**w.calc, **s}
        w.directors_required = _directors_needed(rules, w.kind, amount_kobo)
    if purpose:
        w.purpose = purpose.strip()[:300]
    if beneficiary_id:
        ben = await beneficiaries.usable(db, await db.get(MgBeneficiary, beneficiary_id), g.id)
        w.beneficiary_id = ben.id
    w.round += 1
    await _event(db, w, "edited", user.id, {"round": w.round})
    await tell(db, [u for u in await _officer_ids(db, g.id) if u != user.id], "A request was changed", f"{w.ref_no} was edited and needs approval again.", group_id=g.id, kind=NotificationType.WARNING)
    return as_dict(w)


async def cancel(db: AsyncSession, user, wid, reason: str, *, as_staff: bool = False) -> dict:
    w = await get(db, wid, lock=True)
    if not (reason or "").strip():
        raise GroupError("Give a reason for cancelling")
    if w.status not in ("pending_group_approval", "awaiting_monieking_approval", "approved"):
        raise GroupError("A request that has been claimed or paid cannot be cancelled. Raise a dispute instead.", 409, "bad_state")
    if not as_staff:
        m = await service.get_member(db, w.group_id, user.id)
        if m is None or (w.requested_by != user.id and m.role != "admin"):
            raise GroupError("Only the requester or the group admin can cancel", 403)
    _move(w, "cancelled")
    w.closed_reason = reason.strip()
    await _restore_member_after_exit(db, w)
    await _event(db, w, "cancelled", user.id, {"reason": reason})
    await ledger.audit(db, w.group_id, "withdrawal_cancelled", user.id, {"ref_no": w.ref_no})
    return as_dict(w)


# ── 2. group officers ──────────────────────────────────────────────────────────────────────────────
async def group_decide(db: AsyncSession, rules: Rules, user, wid, approve: bool, reason: str | None = None, auth=None) -> dict:
    w = await get(db, wid, lock=True)
    g = await service.get_group(db, w.group_id)
    m = await service.require_member(db, g.id, user, service.OFFICER_ROLES)
    if m.status != "active":
        raise GroupError("Your membership is not active", 403)
    if w.status != "pending_group_approval":
        raise GroupError("This request is not waiting for group approval", 409, "bad_state")
    if w.requested_by == user.id:
        raise GroupError("You cannot approve your own request", 403, "own_request")
    dup = (await db.execute(select(MgWithdrawalApproval.id).where(MgWithdrawalApproval.withdrawal_id == w.id, MgWithdrawalApproval.stage == "group",
                                                                   MgWithdrawalApproval.round == w.round, MgWithdrawalApproval.approver_id == user.id))).first()
    if dup:
        raise GroupError("You have already voted on this request", 409, "already_voted")
    await payments.step_up(db, rules, user, auth, secret="pin")
    if not approve and not (reason or "").strip():
        raise GroupError("Give a reason for rejecting")
    db.add(MgWithdrawalApproval(withdrawal_id=w.id, stage="group", round=w.round, approver_id=user.id, decision="approve" if approve else "reject", reason=reason))
    await db.flush()
    if not approve:
        _move(w, "rejected")
        w.closed_reason = reason.strip()
        await _restore_member_after_exit(db, w)
        await _event(db, w, "group_rejected", user.id, {"reason": reason})
        await tell(db, [w.requested_by] + await _member_ids(db, g.id), "A withdrawal was rejected", f"{w.ref_no} in {g.name} was rejected by an officer: {reason.strip()[:120]}", group_id=g.id, kind=NotificationType.WARNING)
        return as_dict(w)
    n = int((await db.execute(select(func.count()).select_from(MgWithdrawalApproval).where(MgWithdrawalApproval.withdrawal_id == w.id, MgWithdrawalApproval.stage == "group",
                                                                                           MgWithdrawalApproval.round == w.round, MgWithdrawalApproval.decision == "approve"))).scalar_one())
    await _event(db, w, "group_approved", user.id, {"approvals": n, "of": w.group_approvals_required})
    if n >= w.group_approvals_required:
        _move(w, "approved" if w.directors_required == 0 else "awaiting_monieking_approval")
        await _event(db, w, "group_stage_complete")
        await tell(db, await _member_ids(db, g.id), "A withdrawal was approved by the group", f"{w.ref_no} in {g.name} has the group's approval and now goes to MonieKing.", group_id=g.id)
    return as_dict(w)


# ── 3. limit exceptions ────────────────────────────────────────────────────────────────────────────
async def decide_exception(db: AsyncSession, rules: Rules, user, exception_id, approve: bool, reason: str) -> dict:
    ex = await db.get(MgLimitException, exception_id)
    if ex is None or ex.status != "pending":
        raise GroupError("That exception is not waiting for a decision", 404)
    allowed = set(rules.exception_roles())
    ok = ("director" in allowed and staff.is_director(user)) or bool(await staff.staff_roles(db, user.id) & allowed)
    if not ok:
        raise GroupError("You are not authorised to decide a limit exception", 403, "not_authorised")
    if not (reason or "").strip():
        raise GroupError("Give a reason for your decision")
    w = await get(db, ex.withdrawal_id, lock=True)
    if w.requested_by == user.id:
        raise GroupError("You cannot decide an exception on your own request", 403)
    ex.status, ex.decided_by, ex.decided_at, ex.decision_reason = ("approved" if approve else "rejected"), user.id, datetime.now(timezone.utc), reason.strip()
    w.exception_status = ex.status
    await _event(db, w, f"exception_{ex.status}", user.id, {"reason": reason, "limit_kobo": ex.limit_kobo})
    await ledger.audit(db, w.group_id, f"limit_exception_{ex.status}", user.id, {"ref_no": w.ref_no, "reason": reason})
    if not approve and w.status in ("pending_group_approval", "awaiting_monieking_approval", "approved"):
        w.status, w.closed_reason = "rejected", f"Daily limit exception declined: {reason.strip()}"
        await _restore_member_after_exit(db, w)
        await tell(db, [w.requested_by], "Withdrawal not allowed", f"{w.ref_no}: the request above the daily limit was declined.", group_id=w.group_id, kind=NotificationType.WARNING)
    return as_dict(w)


def _exception_gate(w: MgWithdrawal) -> None:
    if w.exception_status in ("pending", "rejected"):
        raise GroupError("This request is above the daily withdrawal limit and cannot move on until an exception is approved", 409, "exception_needed")


# ── 4. MonieKing director approval ─────────────────────────────────────────────────────────────────
def _require_director(user) -> None:
    if not staff.is_director(user):
        raise GroupError("Only an authorised MonieKing director can do this", 403, "not_director")


async def director_decide(db: AsyncSession, rules: Rules, director, wid, approve: bool, reason: str | None = None, auth=None) -> dict:
    _require_director(director)
    w = await get(db, wid, lock=True)
    if w.status != "awaiting_monieking_approval":
        raise GroupError("This request is not waiting for director approval", 409, "bad_state")
    if await _is_group_member(db, w.group_id, director.id):
        raise GroupError("A director who is a member of this group cannot approve its withdrawals", 403, "conflict_of_interest")
    _exception_gate(w)
    if (await db.execute(select(MgWithdrawalApproval.id).where(MgWithdrawalApproval.withdrawal_id == w.id, MgWithdrawalApproval.stage == "director",
                                                                MgWithdrawalApproval.round == w.round, MgWithdrawalApproval.approver_id == director.id))).first():
        raise GroupError("You have already voted on this request", 409, "already_voted")
    await payments.step_up(db, rules, director, auth, secret="pin", level="director")
    if not approve and not (reason or "").strip():
        raise GroupError("Give a reason for rejecting")
    db.add(MgWithdrawalApproval(withdrawal_id=w.id, stage="director", round=w.round, approver_id=director.id, decision="approve" if approve else "reject", reason=reason))
    await db.flush()
    if not approve:
        _move(w, "rejected")
        w.closed_reason = reason.strip()
        await _restore_member_after_exit(db, w)
        await _event(db, w, "director_rejected", director.id, {"reason": reason})
        await tell(db, [w.requested_by] + await _officer_ids(db, w.group_id), "A withdrawal was rejected by MonieKing", f"{w.ref_no}: {reason.strip()[:140]}", group_id=w.group_id, kind=NotificationType.WARNING)
        return as_dict(w)
    n = int((await db.execute(select(func.count()).select_from(MgWithdrawalApproval).where(MgWithdrawalApproval.withdrawal_id == w.id, MgWithdrawalApproval.stage == "director",
                                                                                           MgWithdrawalApproval.round == w.round, MgWithdrawalApproval.decision == "approve"))).scalar_one())
    await _event(db, w, "director_approved", director.id, {"approvals": n, "of": w.directors_required})
    if n >= w.directors_required:
        _move(w, "approved")
        await _event(db, w, "approved_for_payment")
        await tell(db, await _member_ids(db, w.group_id), "A withdrawal was approved", f"{w.ref_no} is approved and will be paid out.", group_id=w.group_id, kind=NotificationType.SUCCESS)
    return as_dict(w)


# ── 5. claim ───────────────────────────────────────────────────────────────────────────────────────
async def expected_bank_available(db: AsyncSession, is_test: bool, exclude_id=None) -> int:
    bal = (await ledger.treasury_balances(db, is_test))["coop_bank"]
    q = select(func.coalesce(func.sum(MgWithdrawal.net_kobo), 0)).where(MgWithdrawal.status == "processing", MgWithdrawal.destination == "bank", MgWithdrawal.is_test == is_test)
    if exclude_id:
        q = q.where(MgWithdrawal.id != exclude_id)
    return bal - int((await db.execute(q)).scalar_one())


async def payout_account(db: AsyncSession, director, wid) -> dict:
    """The full bank account a claimed payment has to be sent to, for the director who claimed it and must make the transfer.

    Everywhere else in the app the account number is masked. The director who is paying needs the real number, so this
    shows it to that one person only, while the payment is theirs (status 'processing'), and keeps a record of every look."""
    _require_director(director)
    w = await get(db, wid)
    if w.destination != "bank" or w.beneficiary_id is None:
        raise GroupError("This payment does not go to a bank account", 409, "no_bank_account")
    if w.status != "processing" or w.claimed_by != director.id:
        raise GroupError("Only the director who claimed this payment can see the account to pay", 403, "not_your_payment")
    b = await db.get(MgBeneficiary, w.beneficiary_id)
    if b is None:
        raise GroupError("The payout account could not be found", 404, "not_found")
    await ledger.audit(db, w.group_id, "payout_account_viewed", director.id, {"ref_no": w.ref_no})
    return {"ref_no": w.ref_no, "amount_kobo": w.net_kobo, "bank_name": b.bank_name, "account_number": b.account_number,
            "account_name": b.account_name, "name_match": b.name_match}


async def claim(db: AsyncSession, rules: Rules, director, wid) -> dict:
    """Claiming only gives one director responsibility for the request. It is not an approval and it does not move money."""
    _require_director(director)
    w = await get(db, wid, lock=True)
    if w.status != "approved":
        raise GroupError("Only an approved request can be claimed", 409, "bad_state")
    if w.claimed_by is not None:
        raise GroupError("Another director has already claimed this request", 409, "already_claimed")
    if w.destination != "bank":
        raise GroupError("This request is paid into a wallet. Use the wallet payout instead of claiming it for a bank transfer.", 409, "wallet_destination")
    if await _is_group_member(db, w.group_id, director.id):
        raise GroupError("A director who is a member of this group cannot process its withdrawals", 403, "conflict_of_interest")
    _exception_gate(w)
    if await _open_freeze(db, w.group_id) is not None:
        raise GroupError("This group is frozen. Withdrawals are paused.", 423, "group_frozen")
    ben = await beneficiaries.usable(db, await db.get(MgBeneficiary, w.beneficiary_id) if w.beneficiary_id else None, w.group_id) if w.beneficiary_id else None
    if ben is None:
        raise GroupError("The member has not yet given a verified bank account for this payout", 409, "no_beneficiary")
    if rules.get("block_claim_if_bank_short") and not w.is_test:
        room = await expected_bank_available(db, w.is_test, exclude_id=w.id)
        if room < w.net_kobo:
            raise GroupError(f"The Cooperative bank is expected to hold {logic.naira(max(room, 0))} for group payouts but this needs {logic.naira(w.net_kobo)}. Move money from the collections account to the bank first and record it on the Money tab.", 409, "bank_short",
                             {"expected_available_kobo": max(room, 0), "needed_kobo": w.net_kobo})
    w.claimed_by, w.claimed_at = director.id, datetime.now(timezone.utc)
    _move(w, "processing")
    await _event(db, w, "claimed", director.id)
    await ledger.audit(db, w.group_id, "withdrawal_claimed", director.id, {"ref_no": w.ref_no})
    await tell(db, await _officer_ids(db, w.group_id), "Your withdrawal is being processed", f"{w.ref_no} is now with MonieKing for payment.", group_id=w.group_id)
    return as_dict(w, beneficiary=ben)


# ── 6. record the payment ──────────────────────────────────────────────────────────────────────────
async def _pay_ref(db: AsyncSession, w: MgWithdrawal) -> str:
    """The reference each payment ATTEMPT is booked under. The first attempt uses the request's own number, so every existing record is unchanged.
    If a transfer fails (dispute resolved as transfer_failed) and the request is paid again, the new payment gets its own reference
    (MGW-XXXX:p2, :p3 ...). The books refuse a repeated (group, reference, entry type), so without this a failed transfer could never be paid again."""
    failed = int((await db.execute(select(func.count()).select_from(MgWithdrawalEvent).where(MgWithdrawalEvent.withdrawal_id == w.id, MgWithdrawalEvent.action == "dispute_transfer_failed"))).scalar_one())
    return w.ref_no if failed == 0 else f"{w.ref_no}:p{failed + 1}"


async def _book_payout(db: AsyncSession, g: MgGroup, w: MgWithdrawal, actor_id, *, treasury_lines: list[tuple[str, int]]) -> None:
    prefix = KIND_ENTRY[w.kind]
    ref = await _pay_ref(db, w)
    member = w.member_user_id if w.kind != "withdrawal" else None
    if w.kind == "exit":
        ch = int(w.calc.get("group_exit_charge_kobo") or 0)
        if ch > 0:                                           # the leaving charge stays with the group: moved from the leaver's share to the group's
            await ledger.post(db, g, entry_type="adjustment", delta=ch, reference=f"{ref}:xc+", note="Exit charge kept by the group", withdrawal_id=w.id, actor=actor_id)
            await ledger.post(db, g, entry_type="adjustment", delta=-ch, reference=f"{ref}:xc-", member_user_id=w.member_user_id, note="Exit charge", withdrawal_id=w.id, actor=actor_id)
    if w.net_kobo:
        await ledger.post(db, g, entry_type=f"{prefix}_net", delta=-w.net_kobo, reference=ref, member_user_id=member, withdrawal_id=w.id, actor=actor_id, note=w.purpose[:200])
    if w.fee_kobo:
        await ledger.post(db, g, entry_type=f"{prefix}_fee", delta=-w.fee_kobo, reference=ref, member_user_id=member, withdrawal_id=w.id, actor=actor_id, note="Withdrawal charge")
    await ledger.post_treasury(db, f"{w.kind}_paid", treasury_lines, is_test=w.is_test, group_id=g.id, ref_type="withdrawal", ref_id=w.ref_no, actor=actor_id)


async def mark_paid(db: AsyncSession, rules: Rules, director, wid, *, bank_reference: str, payment_details: str, proof_ref: str, transfer_initiator_id, transfer_approver_id, auth=None) -> dict:
    _require_director(director)
    w = await get(db, wid, lock=True)
    g = await service.get_group(db, w.group_id)
    if w.status != "processing" or w.destination != "bank":
        raise GroupError("Only a request being processed can be marked as paid", 409, "bad_state")
    if w.claimed_by != director.id:
        raise GroupError("Only the director who claimed this request can record its payment (unless it was reassigned)", 403, "not_claimant")
    await payments.step_up(db, rules, director, auth, secret="pin", level="director")
    bank_reference, payment_details, proof_ref = (bank_reference or "").strip(), (payment_details or "").strip(), (proof_ref or "").strip()
    if not bank_reference or not proof_ref:
        raise GroupError("A bank transfer reference and the transfer receipt are required before a payment can be marked as paid", 400, "evidence_needed")
    if not transfer_initiator_id or not transfer_approver_id or str(transfer_initiator_id) == str(transfer_approver_id):
        raise GroupError("Name the two different directors: the one who started the bank transfer and the one who approved it at the bank", 400, "two_directors")
    for uid in (transfer_initiator_id, transfer_approver_id):
        u = await db.get(User, uid)
        if u is None or not staff.is_director(u):
            raise GroupError("The people who started and approved the bank transfer must be MonieKing directors", 400, "not_director")
        if await _is_group_member(db, g.id, u.id):
            raise GroupError("A director who is a member of this group cannot take part in paying its money out", 403, "conflict_of_interest")
    if rules.get("payer_not_app_approver"):
        approvers = {a for (a,) in (await db.execute(select(MgWithdrawalApproval.approver_id).where(MgWithdrawalApproval.withdrawal_id == w.id, MgWithdrawalApproval.stage == "director",
                                                                                                    MgWithdrawalApproval.round == w.round))).all()}
        if uuid.UUID(str(transfer_initiator_id)) in approvers:
            raise GroupError("The director who starts the bank transfer cannot also be one of the in-app approvers", 403, "same_person")
    if not w.is_test:
        used = (await db.execute(select(MgWithdrawal.ref_no).where(MgWithdrawal.bank_reference == bank_reference, MgWithdrawal.id != w.id, MgWithdrawal.is_test.is_(False)))).first()
        if used:
            raise GroupError("That bank reference has already been used for another payment", 409, "duplicate_reference")
    if (await db.execute(text("SELECT 1 FROM mg_journal WHERE group_id=:g AND reference=:r AND entry_type LIKE '%\\_net' LIMIT 1"), {"g": g.id, "r": await _pay_ref(db, w)})).first():
        raise GroupError("This payment has already been recorded", 409, "duplicate_payment")
    await _book_payout(db, g, w, director.id, treasury_lines=[("group_pools", -w.amount_kobo), ("coop_bank", -w.net_kobo), ("fees_payable", w.fee_kobo)])
    if w.fee_kobo:
        await ledger.add_fee(db, kind="withdrawal_fee", amount=w.fee_kobo, reference=f"{await _pay_ref(db, w)}:fee", is_test=w.is_test, group_id=g.id, user_id=w.member_user_id or w.requested_by,
                             source_type="withdrawal", source_id=w.ref_no, settle_required=True)
    w.bank_reference, w.payment_details, w.proof_ref = bank_reference, payment_details or None, proof_ref
    w.transfer_initiator_id, w.transfer_approver_id = uuid.UUID(str(transfer_initiator_id)), uuid.UUID(str(transfer_approver_id))
    w.marked_paid_by, w.paid_at = director.id, datetime.now(timezone.utc)
    _move(w, "paid_awaiting_confirmation")
    await _event(db, w, "marked_paid", director.id, {"bank_reference": bank_reference, "initiator": str(transfer_initiator_id), "approver": str(transfer_approver_id)})
    await ledger.audit(db, g.id, "withdrawal_paid", director.id, {"ref_no": w.ref_no, "net_kobo": w.net_kobo, "fee_kobo": w.fee_kobo})
    await tell(db, await _officer_ids(db, g.id), "Payment made: please confirm receipt", f"{w.ref_no}: {logic.naira(w.net_kobo)} was paid. Check the receipt and confirm that it arrived.", group_id=g.id, kind=NotificationType.SUCCESS)
    await tell(db, [x for x in await _member_ids(db, g.id) if x not in await _officer_ids(db, g.id)], "A withdrawal was paid", f"{w.ref_no} was processed.", group_id=g.id)
    if w.member_user_id:
        await tell(db, [w.member_user_id], "Your payment was sent", f"{logic.naira(w.net_kobo)} was sent to your bank account. Reference {bank_reference}.", group_id=g.id, kind=NotificationType.SUCCESS)
    await _finish_member_exit(db, rules, g, w)
    return as_dict(w)


async def pay_to_wallet(db: AsyncSession, rules: Rules, director, wid, auth=None) -> dict:
    """Refunds and distributions the member chose to receive in their MonieKing wallet. No bank transfer, so no claim; the credit happens in one step."""
    _require_director(director)
    w = await get(db, wid, lock=True)
    g = await service.get_group(db, w.group_id)
    if w.status != "approved" or w.destination != "wallet" or not w.member_user_id:
        raise GroupError("Only an approved wallet payout can be paid this way", 409, "bad_state")
    if await _is_group_member(db, g.id, director.id):
        raise GroupError("A director who is a member of this group cannot pay out its money", 403, "conflict_of_interest")
    _exception_gate(w)
    if await _open_freeze(db, g.id) is not None:
        raise GroupError("This group is frozen. Payments are paused.", 423, "group_frozen")
    await payments.step_up(db, rules, director, auth, secret="pin", level="director")
    if not w.is_test:
        from app.models.wallet import TxCategory
        from app.services.wallet_service import credit_wallet, get_or_create_wallet
        wallet = await get_or_create_wallet(db, w.member_user_id)
        await credit_wallet(db, wallet=wallet, amount_kobo=w.net_kobo, category=TxCategory.GROUP_PAYOUT, reference=f"mg:{w.ref_no}", description=f"MonieKing Groups payout: {g.name}",
                            initiated_by=director.id, related_entity_type="mg_payout", related_entity_id=g.id)
    # the money leaves the group's share of Monnify; the charge becomes MonieKing's own income, the rest is now the member's wallet money
    await _book_payout(db, g, w, director.id, treasury_lines=[("group_pools", -w.amount_kobo), ("monnify_group", -w.amount_kobo)])
    if w.fee_kobo:
        await ledger.add_fee(db, kind="withdrawal_fee", amount=w.fee_kobo, reference=f"{await _pay_ref(db, w)}:fee", is_test=w.is_test, group_id=g.id, user_id=w.member_user_id,
                             source_type="withdrawal", source_id=w.ref_no, settle_required=False)
    w.marked_paid_by, w.paid_at, w.confirmed_at = director.id, datetime.now(timezone.utc), datetime.now(timezone.utc)
    w.confirmed_by = w.member_user_id
    _move(w, "confirmed")
    await _event(db, w, "wallet_paid", director.id, {"net_kobo": w.net_kobo})
    await tell(db, [w.member_user_id], "Money added to your wallet", f"{logic.naira(w.net_kobo)} from {g.name} is in your wallet.", group_id=g.id, kind=NotificationType.SUCCESS)
    await _finish_member_exit(db, rules, g, w)
    return as_dict(w)


# ── 7. confirmation and disputes ───────────────────────────────────────────────────────────────────
async def confirm_receipt(db: AsyncSession, user, wid) -> dict:
    w = await get(db, wid, lock=True)
    m = await service.get_member(db, w.group_id, user.id)
    own_payout = w.member_user_id == user.id
    if m is None or (m.role not in service.OFFICER_ROLES and not own_payout):
        raise GroupError("Only the group's officers (or the person paid) can confirm receipt", 403)
    if w.status != "paid_awaiting_confirmation":
        raise GroupError("This payment is not waiting for confirmation", 409, "bad_state")
    w.confirmed_by, w.confirmed_at = user.id, datetime.now(timezone.utc)
    _move(w, "confirmed")
    await _event(db, w, "confirmed", user.id)
    await ledger.audit(db, w.group_id, "withdrawal_confirmed", user.id, {"ref_no": w.ref_no})
    await tell(db, await _member_ids(db, w.group_id), "Withdrawal completed", f"{w.ref_no} was paid and receipt confirmed.", group_id=w.group_id, kind=NotificationType.SUCCESS)
    return as_dict(w)


async def raise_dispute(db: AsyncSession, user, wid, reason: str) -> dict:
    w = await get(db, wid, lock=True)
    m = await service.get_member(db, w.group_id, user.id)
    if m is None or (m.role not in service.OFFICER_ROLES and w.member_user_id != user.id):
        raise GroupError("Only the group's officers (or the person paid) can raise a dispute", 403)
    if not (reason or "").strip():
        raise GroupError("Say what is wrong (for example: the money did not arrive, or the receipt is incorrect)")
    _move(w, "disputed")
    db.add(MgDispute(withdrawal_id=w.id, raised_by=user.id, reason=reason.strip()))
    await _event(db, w, "disputed", user.id, {"reason": reason})
    await ledger.audit(db, w.group_id, "withdrawal_disputed", user.id, {"ref_no": w.ref_no})
    await db.flush()
    from app.groups.models import MgFlag
    db.add(MgFlag(group_id=w.group_id, kind="withdrawal_disputed", detail={"ref_no": w.ref_no, "reason": reason.strip()[:300]}))
    return as_dict(w)


async def resolve_dispute(db: AsyncSession, rules: Rules, user, dispute_id, outcome: str, note: str) -> dict:
    await staff.require_any(db, user, {"risk_officer", "finance_supervisor"}, "resolve a dispute")
    d = await db.get(MgDispute, dispute_id)
    if d is None or d.status != "open":
        raise GroupError("That dispute is not open", 404)
    if outcome not in ("dismissed", "transfer_failed"):
        raise GroupError("Choose dismissed or transfer_failed")
    if not (note or "").strip():
        raise GroupError("Write what was found")
    w = await get(db, d.withdrawal_id, lock=True)
    g = await service.get_group(db, w.group_id)
    d.status, d.resolution_note, d.resolved_by, d.resolved_at = outcome, note.strip(), user.id, datetime.now(timezone.utc)
    if outcome == "dismissed":
        _move(w, "confirmed")
        w.confirmed_at = w.confirmed_at or datetime.now(timezone.utc)
    else:
        await _reverse_payout(db, g, w, user.id)
        _move(w, "approved")
        w.claimed_by = w.claimed_at = w.marked_paid_by = w.paid_at = None
        w.transfer_initiator_id = w.transfer_approver_id = None
    await _event(db, w, f"dispute_{outcome}", user.id, {"note": note})
    await ledger.audit(db, w.group_id, f"dispute_{outcome}", user.id, {"ref_no": w.ref_no})
    await tell(db, await _officer_ids(db, w.group_id) + [d.raised_by], "Your dispute was resolved", f"{w.ref_no}: {note.strip()[:140]}", group_id=w.group_id)
    return as_dict(w)


async def _reverse_payout(db: AsyncSession, g: MgGroup, w: MgWithdrawal, actor_id) -> None:
    """The transfer did not happen: put the group's money, and the charge, back. The original entries stay; reversals are added.
    Only entries that have not been reversed already are reversed, so a second failed attempt can never reverse the first attempt again."""
    ref = await _pay_ref(db, w)
    already = select(MgJournal.reverses_id).where(MgJournal.reverses_id.is_not(None))
    rows = (await db.execute(select(MgJournal).where(MgJournal.group_id == g.id, MgJournal.withdrawal_id == w.id, MgJournal.id.notin_(already),
                                                      MgJournal.entry_type.like("%\\_net") | MgJournal.entry_type.like("%\\_fee")
                                                      | ((MgJournal.entry_type == "adjustment") & MgJournal.reference.like("%:xc_"))))).scalars().all()
    for r in rows:
        await ledger.post(db, g, entry_type="payout_reversal", delta=-r.delta_kobo, reference=f"{w.ref_no}:rev:{r.id}", member_user_id=r.member_user_id, withdrawal_id=w.id,
                          actor=actor_id, note="Transfer did not complete", reverses_id=r.id)
    lines = [("group_pools", w.amount_kobo), ("coop_bank", w.net_kobo), ("fees_payable", -w.fee_kobo)] if w.destination == "bank" else [("group_pools", w.amount_kobo), ("monnify_group", w.amount_kobo)]
    await ledger.post_treasury(db, f"{w.kind}_reversed", lines, is_test=w.is_test, group_id=g.id, ref_type="withdrawal", ref_id=w.ref_no, actor=actor_id, note="Transfer did not complete")
    if w.fee_kobo:
        await ledger.add_fee(db, kind="withdrawal_fee", amount=-w.fee_kobo, reference=f"{ref}:fee:rev", is_test=w.is_test, group_id=g.id, user_id=w.requested_by,
                             source_type="withdrawal", source_id=w.ref_no, settle_required=(w.destination == "bank"))


# ── reassignment ───────────────────────────────────────────────────────────────────────────────────
async def reassign(db: AsyncSession, rules: Rules, authorizer, wid, new_director_id, reason: str) -> dict:
    await staff.require_any(db, authorizer, {"finance_supervisor", "risk_officer"}, "reassign a claimed withdrawal")
    w = await get(db, wid, lock=True)
    if w.status != "processing" or w.claimed_by is None:
        raise GroupError("Only a request that is being processed can be reassigned", 409, "bad_state")
    if not (reason or "").strip():
        raise GroupError("Give a reason for reassigning")
    nd = await db.get(User, new_director_id)
    if nd is None or not staff.is_director(nd) or nd.id == w.claimed_by:
        raise GroupError("Choose a different director", 400, "bad_target")
    if await _is_group_member(db, w.group_id, nd.id):
        raise GroupError("That director is a member of this group", 403, "conflict_of_interest")
    db.add(MgReassignment(withdrawal_id=w.id, from_user_id=w.claimed_by, to_user_id=nd.id, authorized_by=authorizer.id, reason=reason.strip()))
    old = w.claimed_by
    w.claimed_by, w.claimed_at = nd.id, datetime.now(timezone.utc)         # approvals are untouched: reassignment never authorises payment
    await _event(db, w, "reassigned", authorizer.id, {"from": str(old), "to": str(nd.id), "reason": reason})
    await ledger.audit(db, w.group_id, "withdrawal_reassigned", authorizer.id, {"ref_no": w.ref_no})
    await tell(db, [nd.id], "A withdrawal was assigned to you", f"{w.ref_no} is now yours to process.", group_id=w.group_id)
    return as_dict(w)


# ── exits, refunds and closure ─────────────────────────────────────────────────────────────────────
async def _weights(db: AsyncSession, group_id) -> dict:
    members = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == group_id, MgMember.status.in_(("active", "suspended"))))).scalars().all()
    return {u: max(await ledger.member_contributed(db, group_id, u), 0) for u in members}


async def exit_quote(db: AsyncSession, rules: Rules, user, group_id) -> dict:
    """The calculation shown to the member (and the officers) before anything is approved."""
    g = await service.get_group(db, group_id)
    m = await service.require_member(db, g.id, user)
    avail = await ledger.available(db, g.id)
    shares = logic.proportional_split(max(avail, 0), await _weights(db, g.id))
    share = shares.get(user.id, 0)
    owed = int((await db.execute(text("SELECT COALESCE(SUM(due_kobo-paid_kobo),0) FROM mg_obligations WHERE member_id=:m AND paid_kobo<due_kobo"), {"m": m.id})).scalar_one())
    calc = logic.exit_calc(share_kobo=share, exit_charge_bps=g.exit_charge_bps, fee_bps=rules.get("withdrawal_fee_bps"))
    return {**calc, "exit_policy_text": g.exit_policy_text, "outstanding_obligations_kobo": owed, "group_available_kobo": avail,
            "explanation": "Your share is your proportion of the money the group still holds, based on what you have contributed. The group's leaving charge stays with the group. The platform withdrawal charge is taken from what is paid to you."}


async def request_exit(db: AsyncSession, rules: Rules, user, group_id, *, destination: str | None = None, beneficiary_id=None, auth=None) -> dict:
    g = await service.get_group(db, group_id, lock=True)
    m = await service.require_member(db, g.id, user)
    if m.role == "admin":
        raise GroupError("The admin must hand the admin role to someone else (or close the group) before leaving", 409, "admin_cannot_leave")
    if m.role == "officer" and g.status == "active":
        n = int((await db.execute(select(func.count()).select_from(MgMember).where(MgMember.group_id == g.id, MgMember.role == "officer", MgMember.status == "active"))).scalar_one())
        if n - 1 < rules.get("min_officers"):
            raise GroupError("The group would be left with too few officers. Another officer must be named first.", 409, "too_few_officers")
    if (await db.execute(select(MgWithdrawal.id).where(MgWithdrawal.group_id == g.id, MgWithdrawal.member_user_id == user.id, MgWithdrawal.kind == "exit", MgWithdrawal.status.notin_(TERMINAL + ("confirmed",))))).first():
        raise GroupError("You already have an exit request in progress", 409, "exit_open")
    q = await exit_quote(db, rules, user, g.id)
    mode = rules.get("refund_destination")
    dest = destination if (mode == "member_choice" and destination in ("bank", "wallet")) else ("wallet" if mode == "wallet" else "bank")
    if q["gross_kobo"] <= 0:                                  # nothing to pay back: they simply leave
        m.status, m.left_at = "left", datetime.now(timezone.utc)
        await ledger.audit(db, g.id, "member_left", user.id, {"paid_kobo": 0})
        return {"status": "left", "message": "You have left the group. There was no money to pay back.", "calc": q}
    await payments.step_up(db, rules, user, auth, secret="password")
    out = await _request(db, rules, user, g.id, kind="exit", amount=q["gross_kobo"], purpose=f"Exit payment to {user.full_name}", beneficiary_id=beneficiary_id, supporting=[], auth=auth, idem=None,
                         member_user_id=user.id, destination=dest, calc={k: q[k] for k in ("share_kobo", "group_exit_charge_kobo", "outstanding_obligations_kobo")}, skip_step_up=True)
    m.status = "suspended"                                     # no new amounts fall due while the exit is processed
    await ledger.audit(db, g.id, "exit_requested", user.id, {"ref_no": out["ref_no"]})
    return out


async def _restore_member_after_exit(db: AsyncSession, w: MgWithdrawal) -> None:
    if w.kind == "exit" and w.member_user_id:
        m = await service.get_member(db, w.group_id, w.member_user_id)
        if m is not None and m.status == "suspended":
            m.status = "active"


async def _finish_member_exit(db: AsyncSession, rules: Rules, g: MgGroup, w: MgWithdrawal) -> None:
    if w.kind == "exit" and w.member_user_id:
        m = await service.get_member(db, g.id, w.member_user_id)
        if m is not None:
            m.status, m.left_at = "left", datetime.now(timezone.utc)
            await ledger.audit(db, g.id, "member_left", w.member_user_id, {"ref_no": w.ref_no})
    if w.kind == "closure":
        await maybe_finish_closure(db, g)


async def start_closure(db: AsyncSession, rules: Rules, user, group_id, reason: str, auth=None) -> dict:
    """The admin closes the group. What is left is shared in proportion to what each member contributed, never automatically equally."""
    g = await service.get_group(db, group_id, lock=True)
    m = await service.require_member(db, g.id, user, ("admin",))
    if g.status not in ("active", "suspended"):
        raise GroupError("Only an active group can be closed", 409)
    if not (reason or "").strip():
        raise GroupError("Say why the group is closing")
    if await _open_freeze(db, g.id) is not None:
        raise GroupError("This group is frozen and cannot be closed until the freeze is lifted", 423, "group_frozen")
    if (await db.execute(select(MgWithdrawal.id).where(MgWithdrawal.group_id == g.id, MgWithdrawal.status.in_(logic.OPEN_STATUSES)))).first():
        raise GroupError("Finish or cancel the open withdrawals first", 409, "withdrawal_open")
    await payments.step_up(db, rules, user, auth, secret="password")
    g.status = "closing"
    avail = await ledger.available(db, g.id)
    shares = logic.proportional_split(avail, await _weights(db, g.id))
    await ledger.audit(db, g.id, "closure_started", user.id, {"reason": reason, "distributable_kobo": avail})
    created = []
    mode = rules.get("refund_destination")
    for uid, share in shares.items():
        if share <= 0:
            continue
        dest = "wallet" if mode == "wallet" else "bank"
        existing = (await db.execute(select(MgBeneficiary).where(MgBeneficiary.group_id == g.id, MgBeneficiary.owner_user_id == uid, MgBeneficiary.kind == "member_account", MgBeneficiary.status == "active"))).scalars().first()
        out = await _request(db, rules, user, g.id, kind="closure", amount=share, purpose=f"Closing payment: {reason.strip()[:120]}", beneficiary_id=existing.id if existing else None, supporting=[], auth=None, idem=None,
                             member_user_id=uid, destination=dest, calc={"share_kobo": share, "distribution": "proportional to eligible contributions"}, skip_step_up=True)
        created.append(out["ref_no"])
        if dest == "bank" and not existing:
            await tell(db, [uid], "Add your bank account", f"{g.name} is closing. Add a verified bank account so your share can be paid.", group_id=g.id, kind=NotificationType.WARNING)
    await tell(db, await _member_ids(db, g.id), "The group is closing", f"{g.name} is closing: {reason.strip()[:120]}. Each member's share is worked out from what they contributed.", group_id=g.id, kind=NotificationType.WARNING)
    if not created:
        await maybe_finish_closure(db, g)
    return {"status": g.status, "distributions": created, "distributable_kobo": avail}


async def attach_beneficiary(db: AsyncSession, rules: Rules, user, wid, beneficiary_id) -> dict:
    """A member gives their verified account for a refund, exit or closure payout that is waiting for one."""
    w = await get(db, wid, lock=True)
    if w.member_user_id != user.id or w.destination != "bank" or w.status in TERMINAL + ("confirmed", "paid_awaiting_confirmation"):
        raise GroupError("You cannot add an account to this payment", 403)
    ben = await beneficiaries.usable(db, await db.get(MgBeneficiary, beneficiary_id), w.group_id)
    if ben.owner_user_id != user.id or ben.kind != "member_account":
        raise GroupError("That is not your verified account", 400, "bad_beneficiary")
    w.beneficiary_id = ben.id
    await _event(db, w, "beneficiary_attached", user.id, {"account": ben.account_number[-4:]})
    return as_dict(w, beneficiary=ben)


async def maybe_finish_closure(db: AsyncSession, g: MgGroup) -> None:
    if g.status != "closing":
        return
    open_n = (await db.execute(select(func.count()).select_from(MgWithdrawal).where(MgWithdrawal.group_id == g.id, MgWithdrawal.kind == "closure", MgWithdrawal.status.notin_(TERMINAL + ("confirmed", "paid_awaiting_confirmation"))))).scalar_one()
    if open_n == 0 and await ledger.balance(db, g.id) == 0:
        g.status, g.closed_at = "closed", datetime.now(timezone.utc)
        await ledger.audit(db, g.id, "group_closed", None, {})


# ── lists and detail ───────────────────────────────────────────────────────────────────────────────
async def list_for_group(db: AsyncSession, group_id, limit: int = 100) -> list[dict]:
    rows = (await db.execute(select(MgWithdrawal).where(MgWithdrawal.group_id == group_id).order_by(MgWithdrawal.created_at.desc()).limit(limit))).scalars().all()
    return [as_dict(w) for w in rows]


async def detail(db: AsyncSession, w: MgWithdrawal, *, staff_view: bool = False) -> dict:
    ben = await db.get(MgBeneficiary, w.beneficiary_id) if w.beneficiary_id else None
    approvals = (await db.execute(select(MgWithdrawalApproval, User.full_name).join(User, User.id == MgWithdrawalApproval.approver_id)
                                  .where(MgWithdrawalApproval.withdrawal_id == w.id).order_by(MgWithdrawalApproval.created_at))).all()
    events = (await db.execute(select(MgWithdrawalEvent).where(MgWithdrawalEvent.withdrawal_id == w.id).order_by(MgWithdrawalEvent.id))).scalars().all()
    out = as_dict(w, beneficiary=ben)
    out["approvals"] = [{"stage": a.stage, "round": a.round, "approver": name, "decision": a.decision, "reason": a.reason, "at": a.created_at.isoformat()} for a, name in approvals]
    out["events"] = [{"action": e.action, "actor_id": str(e.actor_id) if e.actor_id else None, "data": e.data, "at": e.created_at.isoformat()} for e in events]
    if staff_view:
        out["proof_ref"] = w.proof_ref
        out["beneficiary_full"] = beneficiaries.as_dict(ben, full=True) if ben else None
    elif w.proof_ref:
        out["proof_ref"] = w.proof_ref                     # the group may see the evidence so it can confirm or dispute
    return out

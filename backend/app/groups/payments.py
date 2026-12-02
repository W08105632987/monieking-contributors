"""Paying into a group from a MonieKing wallet.

One database transaction does all of it: check the rules, debit the wallet, allocate to the oldest amounts due, write the group's
book and the treasury book, record any charge separately, and send the receipt. If any step fails nothing is kept, so a failed
payment can never appear as a contribution."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups import ledger, logic, service
from app.groups.errors import GroupError
from app.groups.models import MgCycle, MgFreeze, MgGroup, MgIdempotency, MgMember, MgObligation, MgPayment, MgPaymentAllocation
from app.groups.notify import tell
from app.groups.settings_store import Rules
from app.models.notification import NotificationType

MILESTONES = (25, 50, 75, 100)


class _StepRules:
    """Adapts Groups settings to the cooperative's step-up helper (same PIN / password / fingerprint rules as the rest of the app)."""
    def __init__(self, rules: Rules):
        self._on = bool(rules.get("step_up_required"))

    def get(self, key: str):
        return "all_money" if (key == "step_up_required" and self._on) else "off"


async def step_up(db: AsyncSession, rules: Rules, user, auth, *, secret: str = "pin", level: str = "member") -> None:
    from app.coop.errors import CoopError
    from app.coop.safety import require_step_up
    try:
        await require_step_up(db, _StepRules(rules), user, auth, level=level, secret=secret)
    except CoopError as e:
        raise GroupError(e.message, e.status, e.code)


async def idempotent(db: AsyncSession, user, key: Optional[str], endpoint: str, fn: Callable[[], Awaitable[dict]]) -> dict:
    """Run `fn` once per (key, user). A repeat gets the first answer back and nothing runs again."""
    if not key:
        return await fn()
    key = key.strip()[:120]
    res = await db.execute(insert(MgIdempotency).values(key=key, user_id=user.id, endpoint=endpoint[:120]).on_conflict_do_nothing().returning(MgIdempotency.key))
    if res.first() is None:
        row = await db.get(MgIdempotency, (key, user.id))
        if row is not None and row.endpoint != endpoint[:120]:      # same key, different request: never answer with someone else's result
            raise GroupError("This request key was already used for a different request. Start the request again.", 409, "idempotency_key_reused")
        if row is not None and row.response is not None:
            return row.response
        raise GroupError("This request is already being processed", 409, "in_progress")
    out = await fn()
    row = await db.get(MgIdempotency, (key, user.id))
    row.response = jsonable_encoder(out)
    await db.flush()
    return out


async def _freeze(db: AsyncSession, group_id) -> MgFreeze | None:
    return (await db.execute(select(MgFreeze).where(MgFreeze.group_id == group_id, MgFreeze.lifted_at.is_(None)))).scalar_one_or_none()


async def _owing(db: AsyncSession, member_id):
    rows = (await db.execute(select(MgObligation, MgCycle.cycle_no, MgCycle.due_date).join(MgCycle, MgCycle.id == MgObligation.cycle_id)
                             .where(MgObligation.member_id == member_id, MgObligation.paid_kobo < MgObligation.due_kobo)
                             .order_by(MgCycle.cycle_no).with_for_update(of=MgObligation))).all()
    return rows


async def quote(db: AsyncSession, rules: Rules, user, group_id, amount_kobo: int) -> dict:
    """The breakdown shown BEFORE the member confirms: amount, any charge, what leaves the wallet, what is due."""
    g = await service.get_group(db, group_id)
    m = await service.require_member(db, g.id, user)
    plan = await service.active_plan(db, g.id)
    if plan is None:
        raise GroupError("This group has no active plan yet", 409)
    await service.ensure_obligations(db, g, plan, service.today_utc())
    c = logic.contribution_charge(rules.get("contribution_fee_mode"), amount_kobo, rules.get("contribution_fee_bps"), rules.get("contribution_fee_flat_kobo"))
    owing = [(str(o.id), o.due_kobo - o.paid_kobo) for o, _, _ in await _owing(db, m.id)]
    return {**c, "amount_kobo": amount_kobo, "total_due_kobo": sum(r for _, r in owing), "next_due_kobo": owing[0][1] if owing else 0,
            "charge_disclosure": "A charge is added to what leaves your wallet and is never part of the group's money." if c["fee_kobo"] and rules.get("contribution_fee_mode") == "on_top"
            else "A charge is taken out of your payment and is never part of the group's money." if c["fee_kobo"] else "No charge on this payment."}


async def contribute(db: AsyncSession, rules: Rules, user, group_id, amount_kobo: int, *, auth=None, idempotency_key: str | None = None,
                      skip_step_up: bool = False) -> dict:
    service.feature_open(rules)
    if not isinstance(amount_kobo, int) or amount_kobo <= 0:
        raise GroupError("Enter an amount greater than zero")

    async def run() -> dict:
        return await _contribute(db, rules, user, group_id, amount_kobo, auth=auth, idempotency_key=idempotency_key, skip_step_up=skip_step_up)
    return await idempotent(db, user, idempotency_key, f"contribute:{group_id}:{amount_kobo}", run)


async def _contribute(db: AsyncSession, rules: Rules, user, group_id, amount: int, *, auth, idempotency_key, skip_step_up) -> dict:
    g = await service.get_group(db, group_id, lock=True)
    if g.status != "active":
        raise GroupError("This group is not taking contributions right now", 409, "group_not_active")
    fz = await _freeze(db, g.id)
    if fz is not None and fz.scope == "all":
        raise GroupError("This group is temporarily frozen while MonieKing looks into a concern. Payments are paused.", 423, "group_frozen")
    m = await service.get_member(db, g.id, user.id)
    if m is None:
        raise GroupError("You are not a member of this group", 403, "not_member")
    plan = await service.active_plan(db, g.id)
    if plan is None:
        raise GroupError("This group has no active plan", 409)
    if not g.is_test and not rules.live:
        raise GroupError("Real-money payments are switched off at the moment", 409, "live_off")
    if not skip_step_up:
        await step_up(db, rules, user, auth, secret="pin")
    if not idempotency_key:                                   # no key sent: still stop an obvious accidental double tap
        recent = (await db.execute(select(MgPayment.id).where(MgPayment.user_id == user.id, MgPayment.group_id == g.id, MgPayment.amount_kobo == amount,
                                                              MgPayment.created_at > datetime.now(timezone.utc) - timedelta(seconds=15)))).first()
        if recent:
            raise GroupError("That looks like a duplicate of the payment you just made", 409, "duplicate_payment")

    today = service.today_utc()
    await service.ensure_obligations(db, g, plan, today)
    charge = logic.contribution_charge(rules.get("contribution_fee_mode"), amount, rules.get("contribution_fee_bps"), rules.get("contribution_fee_flat_kobo"))
    credit_in = charge["group_credit_kobo"]
    cap = rules.get("max_group_balance_kobo")
    bal_before = await ledger.balance(db, g.id)
    if cap and bal_before + credit_in > cap:
        raise GroupError(f"This payment would take the group above the {logic.naira(cap)} a group may hold during the pilot. Nothing was taken.", 409, "group_balance_cap",
                         {"room_kobo": max(cap - bal_before, 0)})

    owing_rows = await _owing(db, m.id)
    owing = [(str(o.id), o.due_kobo - o.paid_kobo) for o, _, _ in owing_rows]
    pool = credit_in + m.credit_kobo                          # the member's carried credit is spent first
    try:
        allocs, carry = logic.allocate_payment(owing, pool, allow_partial=plan.allow_partial, allow_overpay=plan.allow_overpay, can_carry=(m.status == "active"))
    except logic.AllocationError as e:
        raise GroupError(str(e), 409, "bad_amount")
    if not allocs and carry == 0:
        raise GroupError("There is nothing due to pay", 409, "nothing_due")

    pid = uuid.uuid4()
    reference = f"MG-PAY-{uuid.uuid4().hex[:14].upper()}"
    if not g.is_test:
        from app.services.wallet_service import debit_wallet, get_or_create_wallet
        from app.models.wallet import TxCategory
        from fastapi import HTTPException
        wallet = await get_or_create_wallet(db, user.id)
        if wallet.is_frozen:
            raise GroupError("Your wallet is frozen. Please contact support.", 409, "wallet_frozen")
        try:
            await debit_wallet(db, wallet=wallet, amount_kobo=charge["wallet_debit_kobo"], category=TxCategory.GROUP_CONTRIBUTION, reference=reference,
                               description=f"MonieKing Groups: {g.name}", initiated_by=user.id, related_entity_type="mg_contribution", related_entity_id=g.id)
        except HTTPException as e:
            raise GroupError(str(e.detail), 409, "wallet_debit_failed")

    pay = MgPayment(id=pid, group_id=g.id, member_id=m.id, user_id=user.id, plan_id=plan.id, amount_kobo=credit_in, fee_kobo=charge["fee_kobo"],
                    wallet_debit_kobo=charge["wallet_debit_kobo"], applied_kobo=0, carried_kobo=0, status="completed", reference=reference,
                    idempotency_key=(idempotency_key or None) and idempotency_key.strip()[:120], is_test=g.is_test)
    db.add(pay)
    await db.flush()
    by_id = {str(o.id): o for o, _, _ in owing_rows}
    applied = []
    for oid, amt in allocs:
        o = by_id[oid]
        o.paid_kobo += amt
        c = await db.get(MgCycle, o.cycle_id)
        o.status = logic.obligation_status(o.due_kobo, o.paid_kobo, today, c.grace_end_date)
        db.add(MgPaymentAllocation(payment_id=pid, obligation_id=o.id, amount_kobo=amt))
        applied.append({"cycle_no": c.cycle_no, "due_date": c.due_date.isoformat(), "amount_kobo": amt, "now": o.status})
    used = sum(a for _, a in allocs)
    m.credit_kobo = carry
    pay.applied_kobo, pay.carried_kobo = used - min(used, (pool - credit_in)), carry
    await db.flush()

    await ledger.post(db, g, entry_type="contribution", delta=credit_in, reference=reference, member_user_id=user.id, payment_id=pid, actor=user.id)
    if g.first_contribution_at is None:
        g.first_contribution_at = datetime.now(timezone.utc)
    await ledger.post_treasury(db, "contribution", [("monnify_group", credit_in), ("group_pools", credit_in)], is_test=g.is_test, group_id=g.id,
                               ref_type="payment", ref_id=reference, actor=user.id)
    if charge["fee_kobo"]:
        await ledger.add_fee(db, kind="contribution_fee", amount=charge["fee_kobo"], reference=f"{reference}:fee", is_test=g.is_test, group_id=g.id, user_id=user.id,
                             source_type="payment", source_id=reference)
    await ledger.audit(db, g.id, "contribution", user.id, {"reference": reference, "amount_kobo": credit_in, "fee_kobo": charge["fee_kobo"]})

    bal_after = bal_before + credit_in
    await tell(db, [user.id], "Payment received", f"{logic.naira(credit_in)} paid into {g.name}. Reference {reference}.", group_id=g.id, kind=NotificationType.SUCCESS)
    if plan.target_kobo:
        before, after = int(100 * bal_before / plan.target_kobo), int(100 * bal_after / plan.target_kobo)
        hit = [p for p in MILESTONES if before < p <= after]
        if hit:
            people = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == g.id, MgMember.status.in_(("active", "suspended"))))).scalars().all()
            await tell(db, people, "Group milestone", f"{g.name} has reached {hit[-1]}% of its target.", group_id=g.id, kind=NotificationType.SUCCESS)
    return {"status": "completed", "reference": reference, "group": g.name, "amount_kobo": credit_in, "fee_kobo": charge["fee_kobo"],
            "wallet_debit_kobo": charge["wallet_debit_kobo"], "applied": applied, "carried_forward_kobo": carry, "group_balance_kobo": bal_after,
            "is_test": g.is_test, "paid_at": datetime.now(timezone.utc).isoformat()}


async def auto_pay_member(db: AsyncSession, rules: Rules, g: MgGroup, m: MgMember) -> dict:
    """Optional, off by default: pays what is due from the member's wallet. A failure tells the member and changes nothing else."""
    from app.models.user import User
    user = await db.get(User, m.user_id)
    owing = await _owing(db, m.id)
    due_now = [(o, c) for o, c, d in owing if d <= service.today_utc()]
    amount = sum(o.due_kobo - o.paid_kobo for o, _ in due_now)
    if amount <= 0:
        return {"status": "nothing_due"}
    try:
        async with db.begin_nested():
            out = await _contribute(db, rules, user, g.id, amount, auth=None, idempotency_key=None, skip_step_up=True)
        return {**out, "status": "paid"}
    except GroupError as e:
        await tell(db, [m.user_id], "Automatic payment did not go through", f"{g.name}: {e.message}", group_id=g.id, kind=NotificationType.WARNING)
        return {"status": "failed", "reason": e.message}


async def receipt(db: AsyncSession, user, reference: str) -> dict:
    p = (await db.execute(select(MgPayment).where(MgPayment.reference == reference))).scalar_one_or_none()
    if p is None or p.user_id != user.id:
        raise GroupError("Receipt not found", 404)
    g = await service.get_group(db, p.group_id)
    return {"reference": p.reference, "group": g.name, "group_no": g.group_no, "amount_kobo": p.amount_kobo, "fee_kobo": p.fee_kobo, "wallet_debit_kobo": p.wallet_debit_kobo,
            "status": p.status, "paid_at": p.created_at.isoformat(), "is_test": p.is_test}

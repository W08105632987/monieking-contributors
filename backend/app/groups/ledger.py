"""The books.

mg_journal           each group's own money book. Append-only (the database blocks UPDATE and DELETE).
mg_treasury_journal  where the real money sits: Monnify, in transit, the Cooperative bank. Every event balances.
mg_fee_ledger        MonieKing's own income, never mixed with group money.
mg_audit             who did what.
Corrections are new entries (reversals or adjustments), never edits.
"""
from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups import logic
from app.groups.errors import GroupError
from app.groups.models import MgAudit, MgFeeLedger, MgGroup, MgJournal, MgTreasuryJournal, MgWithdrawal

ASSET_BUCKETS = ("monnify_group", "in_transit", "coop_bank")
LIABILITY_BUCKETS = ("group_pools", "fees_payable")
BUCKETS = ASSET_BUCKETS + LIABILITY_BUCKETS


async def audit(db: AsyncSession, group_id, action: str, actor_id=None, data: dict | None = None) -> None:
    db.add(MgAudit(group_id=group_id, action=action, actor_id=actor_id, data=data or {}))


# ── each group's own book ──────────────────────────────────────────────────────────────────────────
async def balance(db: AsyncSession, group_id) -> int:
    return int((await db.execute(select(func.coalesce(func.sum(MgJournal.delta_kobo), 0)).where(MgJournal.group_id == group_id))).scalar_one())


async def reserved(db: AsyncSession, group_id) -> int:
    """Money promised to requests that are not paid yet. It cannot be requested twice."""
    q = select(func.coalesce(func.sum(MgWithdrawal.amount_kobo), 0)).where(MgWithdrawal.group_id == group_id, MgWithdrawal.status.in_(logic.OPEN_STATUSES))
    return int((await db.execute(q)).scalar_one())


async def available(db: AsyncSession, group_id) -> int:
    return await balance(db, group_id) - await reserved(db, group_id)


async def member_contributed(db: AsyncSession, group_id, user_id) -> int:
    """What a member has put in and not had refunded: the weight of their share when money is divided."""
    q = select(func.coalesce(func.sum(MgJournal.delta_kobo), 0)).where(
        MgJournal.group_id == group_id, MgJournal.member_user_id == user_id,
        MgJournal.entry_type.in_(("contribution", "contribution_reversal", "refund_net", "refund_fee")))
    return int((await db.execute(q)).scalar_one())


async def post(db: AsyncSession, group: MgGroup, *, entry_type: str, delta: int, reference: str, member_user_id=None,
               payment_id=None, withdrawal_id=None, actor=None, note: str | None = None, reverses_id: int | None = None) -> MgJournal:
    if delta == 0:
        raise GroupError("Nothing to record")
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"mg:{group.id}"})
    new_bal = await balance(db, group.id) + delta
    if new_bal < 0:
        raise GroupError("That would take the group's balance below zero", 409, "negative_balance")
    row = MgJournal(group_id=group.id, member_user_id=member_user_id, entry_type=entry_type, delta_kobo=delta, balance_after=new_bal,
                    reference=reference, payment_id=payment_id, withdrawal_id=withdrawal_id, actor_id=actor, note=note,
                    reverses_id=reverses_id, is_test=group.is_test)
    db.add(row)
    await db.flush()
    return row


# ── the treasury: where the real money sits ────────────────────────────────────────────────────────
async def post_treasury(db: AsyncSession, event: str, lines: list[tuple[str, int]], *, is_test: bool, group_id=None,
                        ref_type: str | None = None, ref_id: str | None = None, actor=None, note: str | None = None) -> uuid.UUID:
    """Post one balanced event. Assets (money we hold) must equal liabilities (what we owe)."""
    lines = [(b, d) for b, d in lines if d != 0]
    if not lines:
        return uuid.uuid4()
    assets = sum(d for b, d in lines if b in ASSET_BUCKETS)
    liabs = sum(d for b, d in lines if b in LIABILITY_BUCKETS)
    if assets != liabs:
        raise ValueError(f"treasury event {event} is not balanced: assets {assets} vs liabilities {liabs}")
    entry = uuid.uuid4()
    for bucket, delta in lines:
        db.add(MgTreasuryJournal(entry_id=entry, event=event, bucket=bucket, side="asset" if bucket in ASSET_BUCKETS else "liability",
                                 delta_kobo=delta, group_id=group_id, ref_type=ref_type, ref_id=ref_id, is_test=is_test, actor_id=actor, note=note))
    await db.flush()
    return entry


async def treasury_balances(db: AsyncSession, is_test: bool) -> dict:
    rows = (await db.execute(select(MgTreasuryJournal.bucket, func.coalesce(func.sum(MgTreasuryJournal.delta_kobo), 0))
                             .where(MgTreasuryJournal.is_test == is_test).group_by(MgTreasuryJournal.bucket))).all()
    out = {b: 0 for b in BUCKETS}
    out.update({b: int(v) for b, v in rows})
    return out


# ── MonieKing's own income ─────────────────────────────────────────────────────────────────────────
async def add_fee(db: AsyncSession, *, kind: str, amount: int, reference: str, is_test: bool, group_id=None, user_id=None,
                  source_type: str | None = None, source_id: str | None = None, settle_required: bool = False, note: str | None = None) -> Optional[MgFeeLedger]:
    if amount == 0:
        return None
    row = MgFeeLedger(kind=kind, amount_kobo=amount, group_id=group_id, user_id=user_id, source_type=source_type, source_id=source_id,
                      settle_required=settle_required, reference=reference, is_test=is_test, note=note)
    db.add(row)
    await db.flush()
    return row

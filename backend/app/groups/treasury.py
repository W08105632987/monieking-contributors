"""Where the real money sits, and how it is proved.

Group contributions are paid from wallets, so the money starts inside Monnify. A finance officer moves it to the Cooperative bank by hand
and records it here (a second person confirms it arrived). Payouts are made from the bank by hand and recorded on the withdrawal. The app
only RECORDS. It tracks what should be in each place so finance can compare it with the real balances."""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups import ledger, logic, staff
from app.groups.errors import GroupError
from app.groups.models import (MgBankRecon, MgDayClosing, MgFeeLedger, MgFeeSettlement, MgFeeSettlementItem, MgGroup, MgSweep, MgWithdrawal)
from app.groups.notify import tell
from app.groups.settings_store import Rules

MOVER_ROLES = {"finance_officer"}
CHECKER_ROLES = {"finance_supervisor", "risk_officer", "finance_officer", "accountant"}


def sweep_dict(s: MgSweep) -> dict:
    return {"id": str(s.id), "direction": s.direction, "amount_kobo": s.amount_kobo, "transfer_date": s.transfer_date.isoformat(), "reference": s.reference,
            "status": s.status, "note": s.note, "recorded_by": str(s.recorded_by), "confirmed_by": str(s.confirmed_by) if s.confirmed_by else None,
            "confirmed_at": s.confirmed_at.isoformat() if s.confirmed_at else None, "is_test": s.is_test, "has_proof": bool(s.proof_ref)}


# ── moving money between Monnify and the bank ──────────────────────────────────────────────────────
async def record_sweep(db: AsyncSession, rules: Rules, user, *, direction: str, amount_kobo: int, transfer_date: date, reference: str, proof_ref: str, note: str | None = None) -> MgSweep:
    await staff.require_any(db, user, MOVER_ROLES, "record a transfer between Monnify and the bank", directors_ok=False)
    if direction not in ("to_bank", "to_monnify"):
        raise GroupError("Choose to_bank or to_monnify")
    if not isinstance(amount_kobo, int) or amount_kobo <= 0:
        raise GroupError("Enter the amount transferred")
    if not (reference or "").strip() or not (proof_ref or "").strip():
        raise GroupError("Record the transfer reference and attach the receipt or proof", 400, "evidence_needed")
    is_test = not rules.live
    bal = await ledger.treasury_balances(db, is_test)
    src = "monnify_group" if direction == "to_bank" else "coop_bank"
    if not is_test and bal[src] < amount_kobo:
        raise GroupError(f"The system expects only {logic.naira(max(bal[src], 0))} to be in {'the collections account' if direction == 'to_bank' else 'the Cooperative bank'} for groups. Check the amount.", 409, "more_than_expected")
    if not is_test and (await db.execute(select(MgSweep.id).where(MgSweep.reference == reference.strip(), MgSweep.is_test.is_(False)))).first():
        raise GroupError("That transfer reference has already been recorded", 409, "duplicate_reference")
    s = MgSweep(direction=direction, amount_kobo=amount_kobo, transfer_date=transfer_date, reference=reference.strip(), proof_ref=proof_ref.strip(), note=note, recorded_by=user.id, is_test=is_test)
    db.add(s)
    await db.flush()
    await ledger.post_treasury(db, "sweep_sent", [(src, -amount_kobo), ("in_transit", amount_kobo)], is_test=is_test, ref_type="sweep", ref_id=str(s.id), actor=user.id, note=f"{direction} {reference}")
    await ledger.audit(db, None, "sweep_recorded", user.id, {"id": str(s.id), "amount_kobo": amount_kobo, "direction": direction})
    return s


async def confirm_sweep(db: AsyncSession, rules: Rules, user, sweep_id, received: bool, note: str | None = None) -> MgSweep:
    """A DIFFERENT person confirms from the bank/Monnify statement that the money arrived (or that it did not)."""
    await staff.require_any(db, user, CHECKER_ROLES, "confirm a transfer")
    s = (await db.execute(select(MgSweep).where(MgSweep.id == sweep_id).with_for_update())).scalar_one_or_none()
    if s is None or s.status != "in_transit":
        raise GroupError("That transfer is not waiting for confirmation", 404)
    if s.recorded_by == user.id:
        raise GroupError("A different person must confirm that the money arrived", 403, "same_person")
    dest = "coop_bank" if s.direction == "to_bank" else "monnify_group"
    back = "monnify_group" if s.direction == "to_bank" else "coop_bank"
    target = dest if received else back
    await ledger.post_treasury(db, "sweep_received" if received else "sweep_failed", [("in_transit", -s.amount_kobo), (target, s.amount_kobo)], is_test=s.is_test,
                               ref_type="sweep", ref_id=str(s.id), actor=user.id, note=note)
    s.status, s.confirmed_by, s.confirmed_at = ("received" if received else "failed"), user.id, datetime.now(timezone.utc)
    if note:
        s.note = ((s.note or "") + f" | {note}").strip(" |")
    await ledger.audit(db, None, f"sweep_{s.status}", user.id, {"id": str(s.id)})
    return s


# ── position: what should be where ─────────────────────────────────────────────────────────────────
async def fees_unsettled(db: AsyncSession, is_test: bool) -> int:
    q = (select(func.coalesce(func.sum(MgFeeLedger.amount_kobo), 0)).where(MgFeeLedger.is_test == is_test, MgFeeLedger.settle_required.is_(True),
                                                                            MgFeeLedger.id.notin_(select(MgFeeSettlementItem.fee_id))))
    return int((await db.execute(q)).scalar_one())


async def position(db: AsyncSession, rules: Rules, is_test: bool) -> dict:
    b = await ledger.treasury_balances(db, is_test)
    pools_ledger = int((await db.execute(text("SELECT COALESCE(SUM(j.delta_kobo),0) FROM mg_journal j JOIN mg_groups g ON g.id=j.group_id WHERE g.is_test = :t"), {"t": is_test})).scalar_one())
    unsettled = await fees_unsettled(db, is_test)

    async def wsum(statuses, dest=None):
        q = select(func.coalesce(func.sum(MgWithdrawal.net_kobo), 0)).where(MgWithdrawal.is_test == is_test, MgWithdrawal.status.in_(statuses))
        return int((await db.execute(q)).scalar_one())
    last = (await db.execute(select(func.max(MgSweep.created_at)).where(MgSweep.is_test == is_test))).scalar_one()
    hours = rules.get("sweep_reminder_hours")
    sweep_due = b["monnify_group"] > 0 and (last is None or (rules.now() - last).total_seconds() > hours * 3600)
    assets = b["monnify_group"] + b["in_transit"] + b["coop_bank"]
    liabs = b["group_pools"] + b["fees_payable"]
    last_recon = (await db.execute(select(MgBankRecon).order_by(MgBankRecon.created_at.desc()).limit(1))).scalar_one_or_none()
    return {"is_test": is_test, "buckets": b,
            "expected_cooperative_bank_kobo": b["coop_bank"], "in_transit_kobo": b["in_transit"], "held_in_monnify_for_groups_kobo": b["monnify_group"],
            "owed_to_groups_kobo": b["group_pools"], "owed_to_monieking_kobo": b["fees_payable"],
            "approved_unpaid_kobo": await wsum(("approved", "claimed")), "processing_kobo": await wsum(("processing",)),
            "awaiting_group_confirmation_kobo": await wsum(("paid_awaiting_confirmation",)), "disputed_kobo": await wsum(("disputed",)),
            "checks": {"assets_equal_liabilities": assets == liabs, "assets_kobo": assets, "liabilities_kobo": liabs,
                       "group_pools_match_group_books": b["group_pools"] == pools_ledger, "group_books_total_kobo": pools_ledger,
                       "fees_payable_match_unsettled_charges": b["fees_payable"] == unsettled, "unsettled_charges_kobo": unsettled},
            "alerts": [a for a in (
                "Money held in Monnify for groups is negative: move money from the Cooperative bank back into Monnify (a refund or payout to a wallet needs it)." if b["monnify_group"] < 0 else None,
                f"No transfer to the bank has been recorded in the last {hours} hours and {logic.naira(b['monnify_group'])} is waiting in Monnify." if sweep_due else None,
                "The treasury does not balance. Stop and investigate." if assets != liabs else None,
                "Group balances do not match the money owed to groups. Stop and investigate." if b["group_pools"] != pools_ledger else None) if a],
            "last_bank_check": None if last_recon is None else {"as_of": last_recon.as_of.isoformat(), "difference_kobo": last_recon.difference_kobo}}


async def record_bank_recon(db: AsyncSession, rules: Rules, user, as_of: date, actual_kobo: int, note: str | None) -> dict:
    await staff.require_any(db, user, {"finance_officer", "accountant"}, "record a bank reconciliation")
    exp = (await ledger.treasury_balances(db, not rules.live))["coop_bank"]
    row = MgBankRecon(as_of=as_of, expected_kobo=exp, actual_kobo=actual_kobo, difference_kobo=actual_kobo - exp, note=note, recorded_by=user.id)
    db.add(row)
    await ledger.audit(db, None, "bank_reconciled", user.id, {"expected_kobo": exp, "actual_kobo": actual_kobo})
    await db.flush()
    if row.difference_kobo != 0:
        from app.groups.models import MgFlag
        db.add(MgFlag(group_id=None, kind="bank_difference", detail={"expected_kobo": exp, "actual_kobo": actual_kobo, "difference_kobo": row.difference_kobo, "as_of": as_of.isoformat()}))
    return {"as_of": as_of.isoformat(), "expected_kobo": exp, "actual_kobo": actual_kobo, "difference_kobo": row.difference_kobo, "matches": row.difference_kobo == 0}


# ── MonieKing's withdrawal charges: owed, settled monthly with proof ───────────────────────────────
async def settle_fees(db: AsyncSession, rules: Rules, user, approver_id, *, period_label: str, reference: str, proof_ref: str, note: str | None = None) -> dict:
    await staff.require_any(db, user, {"finance_officer"}, "settle MonieKing's charges", directors_ok=False)
    from app.models.user import User
    appr = await db.get(User, approver_id)
    if appr is None or appr.id == user.id or not await staff.has_any(db, appr, {"finance_supervisor"}):
        raise GroupError("A different finance supervisor (or director) must approve the settlement", 400, "approver_needed")
    if not (reference or "").strip() or not (proof_ref or "").strip():
        raise GroupError("Record the transfer reference and attach the proof", 400, "evidence_needed")
    is_test = not rules.live
    rows = (await db.execute(select(MgFeeLedger).where(MgFeeLedger.is_test == is_test, MgFeeLedger.settle_required.is_(True),
                                                      MgFeeLedger.id.notin_(select(MgFeeSettlementItem.fee_id))).with_for_update())).scalars().all()
    total = sum(r.amount_kobo for r in rows)
    if total <= 0:
        raise GroupError("There are no unsettled charges", 409, "nothing_to_settle")
    bal = await ledger.treasury_balances(db, is_test)
    if not is_test and bal["coop_bank"] < total:
        raise GroupError("The Cooperative bank is not expected to hold enough to settle this", 409, "bank_short")
    st = MgFeeSettlement(period_label=period_label.strip()[:40], amount_kobo=total, reference=reference.strip(), proof_ref=proof_ref.strip(), transferred_by=user.id,
                         approved_by=appr.id, is_test=is_test, note=note)
    db.add(st)
    await db.flush()
    for r in rows:
        db.add(MgFeeSettlementItem(fee_id=r.id, settlement_id=st.id))
    await ledger.post_treasury(db, "fee_settled", [("coop_bank", -total), ("fees_payable", -total)], is_test=is_test, ref_type="fee_settlement", ref_id=str(st.id), actor=user.id)
    await ledger.audit(db, None, "fees_settled", user.id, {"amount_kobo": total, "items": len(rows), "reference": reference})
    return {"id": str(st.id), "period": st.period_label, "amount_kobo": total, "items": len(rows), "reference": st.reference}


# ── revenue and the day-end close ──────────────────────────────────────────────────────────────────
async def revenue(db: AsyncSession, is_test: bool, start: datetime | None = None, end: datetime | None = None) -> dict:
    q = select(MgFeeLedger.kind, func.coalesce(func.sum(MgFeeLedger.amount_kobo), 0), func.count()).where(MgFeeLedger.is_test == is_test)
    if start:
        q = q.where(MgFeeLedger.created_at >= start)
    if end:
        q = q.where(MgFeeLedger.created_at < end)
    rows = {k: {"amount_kobo": int(a), "entries": int(n)} for k, a, n in (await db.execute(q.group_by(MgFeeLedger.kind))).all()}
    kinds = ("subscription", "withdrawal_fee", "sms", "contribution_fee")     # reported separately, never combined into group funds
    out = {k: rows.get(k, {"amount_kobo": 0, "entries": 0}) for k in kinds}
    out["total_kobo"] = sum(v["amount_kobo"] for v in out.values())
    out["withdrawal_charges_unsettled_kobo"] = await fees_unsettled(db, is_test)
    return out


async def day_close(db: AsyncSession, rules: Rules, user, closing_date: date) -> dict:
    await staff.require_any(db, user, {"accountant", "finance_supervisor"}, "close the day")
    is_test = not rules.live
    if (await db.execute(select(MgDayClosing.id).where(MgDayClosing.closing_date == closing_date, MgDayClosing.is_test == is_test))).first():
        raise GroupError("That day has already been closed", 409, "already_closed")
    pos = await position(db, rules, is_test)
    start = datetime.combine(closing_date, datetime.min.time(), tzinfo=timezone.utc)
    end = datetime.fromordinal(closing_date.toordinal() + 1).replace(tzinfo=timezone.utc)
    paid = (await db.execute(select(func.count(), func.coalesce(func.sum(MgWithdrawal.net_kobo), 0)).where(MgWithdrawal.is_test == is_test, MgWithdrawal.paid_at >= start, MgWithdrawal.paid_at < end))).one()
    groups = int((await db.execute(select(func.count()).select_from(MgGroup).where(MgGroup.is_test == is_test, MgGroup.status == "active"))).scalar_one())
    snap = {"date": closing_date.isoformat(), "position": pos, "revenue_today": await revenue(db, is_test, start, end), "withdrawals_paid_today": {"count": int(paid[0]), "net_kobo": int(paid[1])},
            "active_groups": groups, "balanced": all(v for k, v in pos["checks"].items() if k.endswith(("liabilities", "books", "charges")) and isinstance(v, bool))}
    db.add(MgDayClosing(closing_date=closing_date, is_test=is_test, snapshot=snap, closed_by=user.id))
    await ledger.audit(db, None, "day_closed", user.id, {"date": closing_date.isoformat(), "balanced": snap["balanced"]})
    return snap

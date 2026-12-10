"""Freezes, corrections, subscriptions, SMS, reminders, reports and management oversight."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups import ledger, logic, payments, service, staff, treasury
from app.groups.errors import GroupError
from app.groups.models import (MgAdjustment, MgAudit, MgCycle, MgFlag, MgFreeze, MgGroup, MgJournal, MgMember, MgObligation, MgPayment,
                               MgSmsCharge, MgSmsPref, MgSubscription, MgWithdrawal)
from app.groups.notify import tell
from app.groups.settings_store import Rules
from app.models.notification import NotificationType
from app.models.user import User

MANAGEMENT = {"risk_officer"}


# ── freezing a group ───────────────────────────────────────────────────────────────────────────────
async def freeze_group(db: AsyncSession, rules: Rules, user, group_id, *, scope: str, reason: str, evidence: str | None, actions_taken: str | None = None) -> dict:
    await staff.require_any(db, user, MANAGEMENT, "freeze a group")
    if scope not in ("withdrawals", "all"):
        raise GroupError("Choose whether to pause withdrawals only or all payments")
    if len((reason or "").strip()) < 5:
        raise GroupError("Write the reason for the freeze")
    g = await service.get_group(db, group_id, lock=True)
    if (await db.execute(select(MgFreeze.id).where(MgFreeze.group_id == g.id, MgFreeze.lifted_at.is_(None)))).first():
        raise GroupError("This group is already frozen", 409)
    due = logic.business_days_after(rules.now(), rules.get("freeze_investigation_business_days"))
    f = MgFreeze(group_id=g.id, scope=scope, reason=reason.strip(), evidence=evidence, actions_taken=actions_taken, started_by=user.id, investigation_due_at=due)
    db.add(f)
    await ledger.audit(db, g.id, "group_frozen", user.id, {"scope": scope, "reason": reason, "due": due.isoformat()})
    await db.flush()
    members = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == g.id, MgMember.status.in_(("active", "suspended"))))).scalars().all()
    msg = "Withdrawals" if scope == "withdrawals" else "Payments and withdrawals"
    await tell(db, members, "Your group is temporarily frozen", f"{msg} on {g.name} are paused while MonieKing looks into a concern. Your money is safe and we will update you within {rules.get('freeze_investigation_business_days')} business days.", group_id=g.id, kind=NotificationType.WARNING)
    return {"id": str(f.id), "group_id": str(g.id), "scope": scope, "investigation_due_at": due.isoformat()}


async def freeze_update(db: AsyncSession, user, freeze_id, actions_taken: str, tell_members: bool = True) -> dict:
    await staff.require_any(db, user, MANAGEMENT, "update a freeze")
    f = await db.get(MgFreeze, freeze_id)
    if f is None or f.lifted_at is not None:
        raise GroupError("That freeze is not open", 404)
    f.actions_taken = ((f.actions_taken or "") + f"\n[{datetime.now(timezone.utc).date()}] {actions_taken.strip()}").strip()
    if tell_members:
        f.last_update_sent_at = datetime.now(timezone.utc)
        g = await service.get_group(db, f.group_id)
        members = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == g.id, MgMember.status.in_(("active", "suspended"))))).scalars().all()
        await tell(db, members, "Update on your group", f"{g.name}: the review is still in progress. {actions_taken.strip()[:160]}", group_id=g.id)
    await ledger.audit(db, f.group_id, "freeze_updated", user.id, {"actions": actions_taken[:300]})
    return {"id": str(f.id), "last_update_sent_at": f.last_update_sent_at.isoformat() if f.last_update_sent_at else None}


async def lift_freeze(db: AsyncSession, user, freeze_id, reason: str) -> dict:
    await staff.require_any(db, user, MANAGEMENT, "lift a freeze")
    if not (reason or "").strip():
        raise GroupError("Record why the freeze is being lifted")
    f = await db.get(MgFreeze, freeze_id)
    if f is None or f.lifted_at is not None:
        raise GroupError("That freeze is not open", 404)
    f.lifted_by, f.lifted_at, f.lift_reason = user.id, datetime.now(timezone.utc), reason.strip()
    g = await service.get_group(db, f.group_id)
    await ledger.audit(db, g.id, "freeze_lifted", user.id, {"reason": reason})
    members = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == g.id, MgMember.status.in_(("active", "suspended"))))).scalars().all()
    await tell(db, members, "Your group is no longer frozen", f"{g.name} is back to normal.", group_id=g.id, kind=NotificationType.SUCCESS)
    return {"id": str(f.id), "lifted": True}


async def list_freezes(db: AsyncSession, open_only: bool = True) -> list[dict]:
    q = select(MgFreeze, MgGroup.name, MgGroup.group_no).join(MgGroup, MgGroup.id == MgFreeze.group_id).order_by(MgFreeze.started_at.desc())
    if open_only:
        q = q.where(MgFreeze.lifted_at.is_(None))
    return [{"id": str(f.id), "group_id": str(f.group_id), "group": n, "group_no": no, "scope": f.scope, "reason": f.reason, "evidence": f.evidence, "actions_taken": f.actions_taken,
             "started_at": f.started_at.isoformat(), "investigation_due_at": f.investigation_due_at.isoformat(), "overdue": f.lifted_at is None and f.investigation_due_at < datetime.now(timezone.utc),
             "lifted_at": f.lifted_at.isoformat() if f.lifted_at else None} for f, n, no in (await db.execute(q)).all()]


# ── last-resort admin takeover ─────────────────────────────────────────────────────────────────────
async def assign_admin(db: AsyncSession, user, group_id, new_admin_user_id, *, evidence: str, reason: str) -> dict:
    """Only when the group's own officers cannot manage it. Based on evidence, by management, fully recorded."""
    await staff.require_any(db, user, MANAGEMENT, "assign a new admin")
    if len((evidence or "").strip()) < 10 or not (reason or "").strip():
        raise GroupError("Record the evidence and the reason for stepping in")
    g = await service.get_group(db, group_id, lock=True)
    new = await service.get_member(db, g.id, new_admin_user_id)
    if new is None or new.role != "officer":
        raise GroupError("The new admin must be one of the group's current officers", 400)
    old = (await db.execute(select(MgMember).where(MgMember.group_id == g.id, MgMember.role == "admin", MgMember.status.in_(("active", "suspended"))))).scalar_one_or_none()
    if old is not None:
        old.role = "officer"
        await db.flush()
    new.role = "admin"
    await ledger.audit(db, g.id, "admin_reassigned_by_management", user.id, {"new_admin": str(new_admin_user_id), "old_admin": str(old.user_id) if old else None, "evidence": evidence, "reason": reason})
    members = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == g.id, MgMember.status.in_(("active", "suspended"))))).scalars().all()
    await tell(db, members, "Your group has a new admin", f"{g.name} has a new admin after a review by MonieKing.", group_id=g.id, kind=NotificationType.WARNING)
    return {"group_id": str(g.id), "new_admin": str(new_admin_user_id)}


# ── controlled adjustments: corrections are new entries, never edits ───────────────────────────────
async def propose_adjustment(db: AsyncSession, rules: Rules, user, group_id, *, delta_kobo: int, reason: str, member_user_id=None, asset_bucket: str = "monnify_group") -> dict:
    await staff.require_any(db, user, {"finance_officer", "accountant"}, "propose an adjustment", directors_ok=False)
    if delta_kobo == 0 or len((reason or "").strip()) < 5:
        raise GroupError("Enter the correction amount and the reason")
    if asset_bucket not in ("monnify_group", "coop_bank"):
        raise GroupError("Say whether the money is in the collections account or the Cooperative bank")
    g = await service.get_group(db, group_id)
    significant = abs(delta_kobo) >= rules.get("adjustment_significant_kobo")
    adj = MgAdjustment(group_id=g.id, member_user_id=member_user_id, delta_kobo=delta_kobo, reason=reason.strip(), significant=significant, created_by=user.id,
                       status="pending" if significant else "approved")
    db.add(adj)
    await db.flush()
    await ledger.audit(db, g.id, "adjustment_proposed", user.id, {"id": str(adj.id), "delta_kobo": delta_kobo, "significant": significant, "reason": reason})
    if not significant:
        await _apply_adjustment(db, g, adj, user.id, asset_bucket)
    adj_bucket_note = asset_bucket
    adj.reason = adj.reason if asset_bucket == "monnify_group" else f"{adj.reason} [bucket:{adj_bucket_note}]"
    return {"id": str(adj.id), "status": adj.status, "significant": significant, "needs_second_approval": significant}


async def _apply_adjustment(db: AsyncSession, g: MgGroup, adj: MgAdjustment, actor_id, bucket: str) -> None:
    row = await ledger.post(db, g, entry_type="adjustment", delta=adj.delta_kobo, reference=f"ADJ-{adj.id}", member_user_id=adj.member_user_id, actor=actor_id, note=adj.reason[:300])
    await ledger.post_treasury(db, "adjustment", [("group_pools", adj.delta_kobo), (bucket, adj.delta_kobo)], is_test=g.is_test, group_id=g.id, ref_type="adjustment", ref_id=str(adj.id), actor=actor_id,
                               note="Correction: reconcile against the real balance")
    adj.journal_id, adj.status = row.id, "approved"
    adj.decided_at = datetime.now(timezone.utc)


async def decide_adjustment(db: AsyncSession, user, adjustment_id, approve: bool, reason: str, asset_bucket: str = "monnify_group") -> dict:
    await staff.require_any(db, user, {"finance_supervisor"}, "approve an adjustment")
    adj = await db.get(MgAdjustment, adjustment_id)
    if adj is None or adj.status != "pending":
        raise GroupError("That adjustment is not waiting for approval", 404)
    if adj.created_by == user.id:
        raise GroupError("A different person must approve a significant adjustment", 403, "same_person")
    if not (reason or "").strip():
        raise GroupError("Give a reason for your decision")
    g = await service.get_group(db, adj.group_id)
    adj.decided_by, adj.decision_reason = user.id, reason.strip()
    if approve:
        await _apply_adjustment(db, g, adj, user.id, asset_bucket)
    else:
        adj.status, adj.decided_at = "rejected", datetime.now(timezone.utc)
    await ledger.audit(db, g.id, f"adjustment_{adj.status}", user.id, {"id": str(adj.id)})
    return {"id": str(adj.id), "status": adj.status}


# ── subscriptions: group Premium, paid by the admin, never blocks money or records ─────────────────
async def buy_premium(db: AsyncSession, rules: Rules, user, group_id, *, auth=None, idempotency_key: str | None = None) -> dict:
    async def run() -> dict:
        service.feature_open(rules)
        g = await service.get_group(db, group_id, lock=True)
        await service.require_member(db, g.id, user, ("admin",))
        price = rules.get("premium_annual_price_kobo")
        if price <= 0:
            raise GroupError("Premium is not on sale yet", 409, "not_on_sale")
        today = service.today_utc()
        current = (await db.execute(select(MgSubscription).where(MgSubscription.group_id == g.id, MgSubscription.tier == "premium", MgSubscription.status == "active").order_by(MgSubscription.ends_on.desc()))).scalars().first()
        starts = current.ends_on if current and current.ends_on and current.ends_on > today else today      # renewing early adds a year on the end
        await payments.step_up(db, rules, user, auth, secret="pin")
        ref = f"MG-SUB-{uuid.uuid4().hex[:12].upper()}"
        if not g.is_test:
            from fastapi import HTTPException
            from app.models.wallet import TxCategory
            from app.services.wallet_service import debit_wallet, get_or_create_wallet
            wallet = await get_or_create_wallet(db, user.id)             # always the admin's own wallet, never the group's money
            try:
                await debit_wallet(db, wallet=wallet, amount_kobo=price, category=TxCategory.GROUP_SUBSCRIPTION, reference=ref, description=f"MonieKing Groups Premium: {g.name}",
                                   initiated_by=user.id, related_entity_type="mg_subscription", related_entity_id=g.id)
            except HTTPException as e:
                raise GroupError(str(e.detail), 409, "wallet_debit_failed")
        sub = MgSubscription(group_id=g.id, tier="premium", status="active", starts_on=starts, ends_on=date(starts.year + 1, starts.month, min(starts.day, 28)) if (starts.month == 2 and starts.day > 28) else date(starts.year + 1, starts.month, starts.day),
                             price_kobo=price, paid_by=user.id, payment_reference=ref)
        db.add(sub)
        g.tier = "premium"
        await ledger.add_fee(db, kind="subscription", amount=price, reference=ref, is_test=g.is_test, group_id=g.id, user_id=user.id, source_type="subscription", source_id=ref)
        await ledger.audit(db, g.id, "premium_bought", user.id, {"price_kobo": price, "ends_on": sub.ends_on.isoformat()})
        await tell(db, [user.id], "Premium is active", f"{g.name} is on Premium until {sub.ends_on.isoformat()}.", group_id=g.id, kind=NotificationType.SUCCESS)
        return {"tier": "premium", "ends_on": sub.ends_on.isoformat(), "price_kobo": price, "reference": ref, "is_test": g.is_test}
    return await payments.idempotent(db, user, idempotency_key, f"premium:{group_id}", run)


async def expire_subscriptions(db: AsyncSession, today: date) -> int:
    """An expired group simply goes back to Free. Its money, records and obligations are untouched."""
    n = 0
    for sub in (await db.execute(select(MgSubscription).where(MgSubscription.tier == "premium", MgSubscription.status == "active", MgSubscription.ends_on < today))).scalars().all():
        sub.status = "expired"
        still = (await db.execute(select(MgSubscription.id).where(MgSubscription.group_id == sub.group_id, MgSubscription.tier == "premium", MgSubscription.status == "active", MgSubscription.ends_on >= today))).first()
        if not still:
            g = await db.get(MgGroup, sub.group_id)
            g.tier = "free"
            await tell(db, [sub.paid_by] if sub.paid_by else [], "Premium has ended", f"{g.name} is back on the Free package. Your money and records are not affected.", group_id=g.id)
        n += 1
    return n


# ── SMS: opt-in per member, fee shown first ────────────────────────────────────────────────────────
async def sms_status(db: AsyncSession, user) -> dict:
    from app.services.sms_service import get_fee_kobo
    p = await db.get(MgSmsPref, user.id)
    return {"enabled": bool(p and p.enabled), "fee_per_sms_kobo": await get_fee_kobo(db), "note": "Optional. You are charged this fee for each SMS segment sent to you, and only after you turn it on."}


async def set_sms(db: AsyncSession, user, enabled: bool, accepted_fee_kobo: int | None) -> dict:
    from app.services.sms_service import get_fee_kobo
    fee = await get_fee_kobo(db)
    if enabled:
        if not getattr(user, "phone_number", None):
            raise GroupError("Add a phone number to your profile first")
        if accepted_fee_kobo != fee:
            raise GroupError("The SMS price has changed. Please review it and confirm again.", 409, "fee_changed", {"fee_per_sms_kobo": fee})
    p = await db.get(MgSmsPref, user.id)
    if p is None:
        p = MgSmsPref(user_id=user.id)
        db.add(p)
    p.enabled, p.fee_shown_kobo, p.updated_at = enabled, fee if enabled else None, datetime.now(timezone.utc)
    if enabled:
        p.consented_at = datetime.now(timezone.utc)
    await db.flush()
    return {"enabled": enabled, "fee_per_sms_kobo": fee}


async def send_group_sms(db: AsyncSession, user: User, group: MgGroup, text_: str) -> dict:
    """Only to members who opted in; the fee is taken after the provider accepts the message and shows separately in their history. Never raises."""
    out = {"sent": False, "charged_kobo": 0}
    try:
        p = await db.get(MgSmsPref, user.id)
        if p is None or not p.enabled or not user.phone_number or group.is_test:
            return out
        from app.integrations.termii import send_sms
        from app.services.sms_service import compact, count_segments, get_fee_kobo
        body = compact(text_)
        segs = count_segments(body)["segments"]
        if not await send_sms(user.phone_number, body):
            return out
        out["sent"] = True
        fee = (await get_fee_kobo(db)) * segs
        if fee > 0:
            from app.models.wallet import TxCategory
            from app.services.wallet_service import debit_wallet, get_or_create_wallet
            ref = f"MG-SMS-{uuid.uuid4().hex[:14].upper()}"
            wallet = await get_or_create_wallet(db, user.id)
            await debit_wallet(db, wallet=wallet, amount_kobo=fee, category=TxCategory.SMS_FEE, reference=ref, description=f"MonieKing Groups SMS ({segs})", initiated_by=user.id,
                               allow_negative=True, related_entity_type="sms_fee")
            db.add(MgSmsCharge(user_id=user.id, group_id=group.id, segments=segs, fee_kobo=fee, reference=ref))
            await ledger.add_fee(db, kind="sms", amount=fee, reference=ref, is_test=False, group_id=group.id, user_id=user.id, source_type="sms", source_id=ref)
            out["charged_kobo"] = fee
    except Exception:
        pass
    return out


# ── reminders and automatic payments (run daily by the scheduler) ──────────────────────────────────
async def run_daily(db: AsyncSession, rules: Rules, today: date | None = None) -> dict:
    today = today or service.today_utc()
    stats = {"groups": 0, "reminders": 0, "auto_paid": 0, "auto_failed": 0}
    for g in (await db.execute(select(MgGroup).where(MgGroup.status == "active"))).scalars().all():
        plan = await service.active_plan(db, g.id)
        if plan is None:
            continue
        stats["groups"] += 1
        await service.ensure_obligations(db, g, plan, today)
        await service.refresh_statuses(db, g.id, today)
        if rules.get("auto_pay_enabled"):
            for m in (await db.execute(select(MgMember).where(MgMember.group_id == g.id, MgMember.status == "active", MgMember.auto_pay.is_(True)))).scalars().all():
                r = await payments.auto_pay_member(db, rules, g, m)
                stats["auto_paid" if r["status"] == "paid" else "auto_failed" if r["status"] == "failed" else "reminders"] += 0 if r["status"] == "nothing_due" else 1
        offsets = logic.reminder_days(plan.frequency)
        rows = (await db.execute(select(MgObligation, MgCycle).join(MgCycle, MgCycle.id == MgObligation.cycle_id).where(MgObligation.group_id == g.id, MgObligation.paid_kobo < MgObligation.due_kobo))).all()
        for o, c in rows:
            off = (today - c.due_date).days
            if off not in offsets:
                continue
            tag = f"reminder:{o.id}:{off}"
            if (await db.execute(select(MgAudit.id).where(MgAudit.group_id == g.id, MgAudit.action == tag))).first():
                continue
            left = o.due_kobo - o.paid_kobo
            title = "Contribution due soon" if off < 0 else "Contribution due today" if off == 0 else "Contribution overdue"
            when = f"in {-off} day(s)" if off < 0 else "today" if off == 0 else f"{off} day(s) ago"
            await tell(db, [o.user_id], title, f"{g.name}: {logic.naira(left)} is due {when}.", group_id=g.id, kind=NotificationType.WARNING if off > 0 else NotificationType.INFO)
            u = await db.get(User, o.user_id)
            await send_group_sms(db, u, g, f"MonieKing Groups: {g.name} {logic.naira(left)} due {when}.")
            db.add(MgAudit(group_id=g.id, action=tag, data={}))
            stats["reminders"] += 1
    stats["expired_subscriptions"] = await expire_subscriptions(db, today)
    stats["freeze_updates_due"] = await _freeze_reminders(db)
    stats["unclaimed_flagged"] = await flag_unclaimed(db, rules)
    return stats


async def _freeze_reminders(db: AsyncSession) -> int:
    n, now = 0, datetime.now(timezone.utc)
    for f in (await db.execute(select(MgFreeze).where(MgFreeze.lifted_at.is_(None), MgFreeze.investigation_due_at < now))).scalars().all():
        if f.last_update_sent_at is None or f.last_update_sent_at < f.investigation_due_at:
            if not (await db.execute(select(MgFlag.id).where(MgFlag.kind == "freeze_update_due", MgFlag.detail["freeze_id"].astext == str(f.id), MgFlag.status == "open"))).first():
                db.add(MgFlag(group_id=f.group_id, kind="freeze_update_due", detail={"freeze_id": str(f.id)}))
                n += 1
    return n


async def flag_unclaimed(db: AsyncSession, rules: Rules) -> int:
    """Money nobody has collected for a long time is flagged for management review. Nothing is ever taken or moved automatically."""
    cutoff = rules.now() - timedelta(days=30 * rules.get("unclaimed_funds_months"))
    n = 0
    for w in (await db.execute(select(MgWithdrawal).where(MgWithdrawal.kind.in_(("exit", "refund", "closure")), MgWithdrawal.status.in_(("approved", "pending_group_approval", "awaiting_monieking_approval")), MgWithdrawal.created_at < cutoff))).scalars().all():
        if not (await db.execute(select(MgFlag.id).where(MgFlag.kind == "unclaimed_funds", MgFlag.detail["ref_no"].astext == w.ref_no))).first():
            db.add(MgFlag(group_id=w.group_id, kind="unclaimed_funds", detail={"ref_no": w.ref_no, "amount_kobo": w.amount_kobo}))
            await tell(db, [w.member_user_id] if w.member_user_id else [], "Money is waiting for you", f"{logic.naira(w.amount_kobo)} from your group is waiting. Add your bank account to claim it.", group_id=w.group_id, kind=NotificationType.WARNING)
            n += 1
    return n


# ── reports ────────────────────────────────────────────────────────────────────────────────────────
async def ledger_page(db: AsyncSession, group_id, *, limit: int = 100, before_id: int | None = None, member_user_id=None) -> list[dict]:
    q = select(MgJournal, User.full_name).outerjoin(User, User.id == MgJournal.member_user_id).where(MgJournal.group_id == group_id)
    if member_user_id:
        q = q.where(MgJournal.member_user_id == member_user_id)
    if before_id:
        q = q.where(MgJournal.id < before_id)
    rows = (await db.execute(q.order_by(MgJournal.id.desc()).limit(min(limit, 500)))).all()
    return [{"id": j.id, "at": j.created_at.isoformat(), "type": j.entry_type, "amount_kobo": j.delta_kobo, "balance_after_kobo": j.balance_after, "reference": j.reference,
             "member": name, "note": j.note, "reverses_id": j.reverses_id} for j, name in rows]


async def member_statement(db: AsyncSession, user, group_id) -> dict:
    """Every member can always see and download their own statement, whatever package the group is on."""
    g = await service.get_group(db, group_id)
    await service.require_member(db, g.id, user)
    pays = (await db.execute(select(MgPayment).where(MgPayment.group_id == g.id, MgPayment.user_id == user.id).order_by(MgPayment.created_at))).scalars().all()
    owing = (await db.execute(select(func.coalesce(func.sum(MgObligation.due_kobo - MgObligation.paid_kobo), 0)).where(MgObligation.group_id == g.id, MgObligation.user_id == user.id))).scalar_one()
    entries = await ledger_page(db, g.id, limit=500, member_user_id=user.id)
    return {"group": g.name, "group_no": g.group_no, "is_test": bool(g.is_test), "member": user.full_name, "total_contributed_kobo": await ledger.member_contributed(db, g.id, user.id),
            "outstanding_kobo": int(owing), "payments": [{"reference": p.reference, "at": p.created_at.isoformat(), "amount_kobo": p.amount_kobo, "fee_kobo": p.fee_kobo, "status": p.status} for p in pays],
            "entries": entries[::-1]}


def to_csv(rows: list[dict], columns: list[str]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(columns)
    for r in rows:
        w.writerow([("'" + str(r.get(c)) if isinstance(r.get(c), str) and str(r.get(c))[:1] in "=+-@" else r.get(c, "")) for c in columns])   # no spreadsheet formula injection
    return buf.getvalue()


async def overview(db: AsyncSession, rules: Rules, is_test: bool) -> dict:
    cnt = lambda *w: select(func.count()).select_from(MgGroup).where(MgGroup.is_test == is_test, *w)
    status_rows = (await db.execute(select(MgWithdrawal.status, func.count(), func.coalesce(func.sum(MgWithdrawal.amount_kobo), 0)).where(MgWithdrawal.is_test == is_test).group_by(MgWithdrawal.status))).all()
    vol = (await db.execute(select(func.count(), func.coalesce(func.sum(MgPayment.amount_kobo), 0)).where(MgPayment.is_test == is_test, MgPayment.status == "completed"))).one()
    members = int((await db.execute(select(func.count(func.distinct(MgMember.user_id))).join(MgGroup, MgGroup.id == MgMember.group_id).where(MgGroup.is_test == is_test, MgMember.status.in_(("active", "suspended"))))).scalar_one())
    ov = (await db.execute(select(func.count(), func.coalesce(func.sum(MgObligation.due_kobo - MgObligation.paid_kobo), 0)).join(MgGroup, MgGroup.id == MgObligation.group_id).where(MgGroup.is_test == is_test, MgObligation.status == "overdue"))).one()
    return {"is_test": is_test, "groups_total": int((await db.execute(cnt())).scalar_one()), "groups_active": int((await db.execute(cnt(MgGroup.status == "active"))).scalar_one()),
            "groups_premium": int((await db.execute(cnt(MgGroup.tier == "premium"))).scalar_one()), "groups_frozen": len(await list_freezes(db, True)), "members_total": members,
            "contributions": {"count": int(vol[0]), "volume_kobo": int(vol[1])},
            "withdrawals_by_status": {s: {"count": int(n), "amount_kobo": int(a)} for s, n, a in status_rows},
            "overdue": {"obligations": int(ov[0]), "amount_kobo": int(ov[1])},
            "open_flags": int((await db.execute(select(func.count()).select_from(MgFlag).where(MgFlag.status == "open"))).scalar_one()),
            "revenue": await treasury.revenue(db, is_test), "position": await treasury.position(db, rules, is_test)}


async def search_groups(db: AsyncSession, *, q: str | None, status: str | None, is_test: bool | None, limit: int = 50, offset: int = 0) -> list[dict]:
    st = select(MgGroup).order_by(MgGroup.created_at.desc()).limit(min(limit, 200)).offset(offset)
    if q:
        like = f"%{q.strip()}%"
        st = st.where(or_(MgGroup.name.ilike(like), MgGroup.group_no.ilike(like)))
    if status:
        st = st.where(MgGroup.status == status)
    if is_test is not None:
        st = st.where(MgGroup.is_test == is_test)
    out = []
    for g in (await db.execute(st)).scalars().all():
        out.append({"id": str(g.id), "group_no": g.group_no, "name": g.name, "status": g.status, "tier": g.tier, "is_test": g.is_test, "balance_kobo": await ledger.balance(db, g.id),
                    "members": await service.active_member_count(db, g.id), "created_at": g.created_at.isoformat()})
    return out


async def staff_queue(db: AsyncSession) -> dict:
    """What directors and finance need to look at."""
    from app.groups.models import MgLimitException, MgBeneficiary, MgSweep, MgDispute
    wd = lambda *s: select(MgWithdrawal).where(MgWithdrawal.status.in_(s)).order_by(MgWithdrawal.created_at)
    from app.groups import withdrawals as W
    names = {str(i): (n, no) for i, n, no in (await db.execute(select(MgGroup.id, MgGroup.name, MgGroup.group_no))).all()}

    def wdict(w):
        d = W.as_dict(w)
        d["group"], d["group_no"] = names.get(d["group_id"], (None, None))
        return d
    return {"awaiting_director_approval": [wdict(w) for w in (await db.execute(wd("awaiting_monieking_approval"))).scalars().all()],
            "ready_to_claim": [wdict(w) for w in (await db.execute(wd("approved"))).scalars().all()],
            "processing": [wdict(w) for w in (await db.execute(wd("processing"))).scalars().all()],
            "awaiting_group_confirmation": [wdict(w) for w in (await db.execute(wd("paid_awaiting_confirmation"))).scalars().all()],
            "disputed": [{**wdict(w)} for w in (await db.execute(wd("disputed"))).scalars().all()],
            "open_disputes": [{"id": str(d.id), "withdrawal_id": str(d.withdrawal_id), "reason": d.reason, "raised_at": d.created_at.isoformat()} for d in (await db.execute(select(MgDispute).where(MgDispute.status == "open"))).scalars().all()],
            "limit_exceptions": [{"id": str(e.id), "withdrawal_id": str(e.withdrawal_id), "limit_kobo": e.limit_kobo, "total_requested_kobo": e.total_requested_kobo, "at": e.created_at.isoformat()} for e in (await db.execute(select(MgLimitException).where(MgLimitException.status == "pending"))).scalars().all()],
            "accounts_to_verify": [{"id": str(b.id), "group_id": str(b.group_id), "group": names.get(str(b.group_id), (None,))[0], "status": b.status, "kind": b.kind, "name_match": b.name_match, "bank_name": b.bank_name, "account_name": b.account_name, "account_masked": logic.mask_account(b.account_number)} for b in (await db.execute(select(MgBeneficiary).where(MgBeneficiary.status.in_(("pending_review", "pending_second_approval"))))).scalars().all()],
            "transfers_to_confirm": [treasury.sweep_dict(s) for s in (await db.execute(select(MgSweep).where(MgSweep.status == "in_transit"))).scalars().all()],
            "adjustments_to_approve": [{"id": str(a.id), "group_id": str(a.group_id), "delta_kobo": a.delta_kobo, "reason": a.reason} for a in (await db.execute(select(MgAdjustment).where(MgAdjustment.status == "pending"))).scalars().all()],
            "flags": [{"id": str(f.id), "group_id": str(f.group_id) if f.group_id else None, "kind": f.kind, "detail": f.detail, "at": f.created_at.isoformat()} for f in (await db.execute(select(MgFlag).where(MgFlag.status == "open").order_by(MgFlag.created_at.desc()).limit(100))).scalars().all()]}

"""MonieKing Groups: endpoints for MonieKing staff (directors, finance, risk). Each action also checks the finance role it needs."""
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.coop.safety import AuthBody
from app.core.database import get_db
from app.core.dependencies import DirectorOnly, DirectorOrAdmin
from app.groups import admin, beneficiaries, ledger, pilot_tools, service, settings_store, staff, treasury, withdrawals as W
from app.groups.errors import GroupError
from app.groups.models import MgBeneficiary, MgFlag, MgGroup, MgMember, MgPilotUser, MgSetting, MgSettingChange, MgStaffRole
from app.groups.settings_store import Rules, load_rules
from app.models.user import User

router = APIRouter(prefix="/groups-admin", tags=["groups-admin"])


async def _rules(db: AsyncSession = Depends(get_db)) -> Rules:
    return await load_rules(db)


R = Depends(_rules)


class SettingBody(BaseModel):
    value: str
    reason: str = Field(min_length=3)
    effective_on: Optional[date] = None


class RoleGrantBody(BaseModel):
    user_id: uuid.UUID
    role: str


class PilotBody(BaseModel):
    user_id: uuid.UUID


class DirDecisionBody(BaseModel):
    approve: bool
    reason: Optional[str] = None
    auth: Optional[AuthBody] = None


class PaidBody(BaseModel):
    bank_reference: str
    payment_details: str = ""
    proof_ref: str
    transfer_initiator_id: uuid.UUID
    transfer_approver_id: uuid.UUID
    auth: Optional[AuthBody] = None


class AuthOnly(BaseModel):
    auth: Optional[AuthBody] = None


class ReassignBody(BaseModel):
    new_director_id: uuid.UUID
    reason: str


class ReasonBody(BaseModel):
    reason: str


class DecideBody(BaseModel):
    approve: bool
    reason: str


class ResolveBody(BaseModel):
    outcome: str
    note: str


class ReviewBody(BaseModel):
    approve: bool
    note: Optional[str] = None


class SweepBody(BaseModel):
    direction: str = "to_bank"
    amount_kobo: int = Field(gt=0)
    transfer_date: date
    reference: str
    proof_ref: str
    note: Optional[str] = None


class ConfirmSweepBody(BaseModel):
    received: bool
    note: Optional[str] = None


class ReconBody(BaseModel):
    as_of: date
    actual_kobo: int
    note: Optional[str] = None


class SettleBody(BaseModel):
    approver_id: uuid.UUID
    period_label: str
    reference: str
    proof_ref: str
    note: Optional[str] = None


class DayCloseBody(BaseModel):
    closing_date: date


class FreezeBody(BaseModel):
    scope: str = "withdrawals"
    reason: str
    evidence: Optional[str] = None
    actions_taken: Optional[str] = None


class FreezeUpdateBody(BaseModel):
    actions_taken: str
    tell_members: bool = True


class AdjustBody(BaseModel):
    delta_kobo: int
    reason: str
    member_user_id: Optional[uuid.UUID] = None
    asset_bucket: str = "monnify_group"


class AdjustDecideBody(BaseModel):
    approve: bool
    reason: str
    asset_bucket: str = "monnify_group"


class AssignAdminBody(BaseModel):
    new_admin_user_id: uuid.UUID
    evidence: str
    reason: str


# ── overview and queue ─────────────────────────────────────────────────────────────────────────────
@router.get("/overview")
async def overview(user: DirectorOrAdmin, live: bool = False, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await admin.overview(db, rules, is_test=not live)


@router.get("/queue")
async def queue(user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return await admin.staff_queue(db)


@router.get("/me")
async def my_staff_roles(user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return {"system_role": staff.role_of(user), "finance_roles": sorted(await staff.staff_roles(db, user.id))}


@router.get("/groups")
async def groups(user: DirectorOrAdmin, q: Optional[str] = None, status: Optional[str] = None, live: Optional[bool] = None, limit: int = Query(50, le=200), offset: int = 0, db: AsyncSession = Depends(get_db)):
    return {"groups": await admin.search_groups(db, q=q, status=status, is_test=None if live is None else not live, limit=limit, offset=offset)}


@router.get("/groups/{group_id}")
async def group_detail(group_id: uuid.UUID, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g = await service.get_group(db, group_id)
    viewer = MgMember(group_id=g.id, user_id=user.id, role="officer", status="active")      # not saved: lets staff see amounts
    out = await service.dashboard(db, rules, g, viewer)
    out["my_role"] = None
    out["members"] = await service.member_list(db, g, viewer)
    out["withdrawals"] = await W.list_for_group(db, g.id)
    out["freezes"] = [f for f in await admin.list_freezes(db, False) if f["group_id"] == str(g.id)]
    out["beneficiaries"] = [beneficiaries.as_dict(b, full=True) for b in await beneficiaries.for_group(db, g.id, include_member=True)]
    return out


@router.get("/groups/{group_id}/ledger")
async def staff_ledger(group_id: uuid.UUID, user: DirectorOrAdmin, limit: int = Query(200, le=500), before_id: Optional[int] = None, db: AsyncSession = Depends(get_db)):
    return {"balance_kobo": await ledger.balance(db, group_id), "entries": await admin.ledger_page(db, group_id, limit=limit, before_id=before_id)}


# ── settings (everything management can change without a code change) ──────────────────────────────
@router.get("/settings")
async def get_settings(user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return {"settings": await settings_store.describe(db)}


@router.put("/settings/{key}")
async def put_setting(key: str, body: SettingBody, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    if key in settings_store.HIDDEN_KEYS:
        raise GroupError("Use the Pilot tools for this one")
    return await settings_store.set_setting(db, key, body.value, user.id, body.reason, body.effective_on)


@router.get("/settings/{key}/history")
async def setting_history(key: str, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(MgSettingChange, User.full_name).outerjoin(User, User.id == MgSettingChange.changed_by).where(MgSettingChange.key == key).order_by(MgSettingChange.created_at.desc()).limit(100))).all()
    return {"history": [{"old": c.old_value, "new": c.new_value, "reason": c.reason, "by": n, "at": c.created_at.isoformat(), "effective_on": c.effective_on.isoformat() if c.effective_on else None} for c, n in rows]}


@router.get("/staff-roles")
async def list_roles(user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(MgStaffRole, User.full_name).join(User, User.id == MgStaffRole.user_id))).all()
    return {"roles": [{"user_id": str(r.user_id), "name": n, "role": r.role} for r, n in rows]}


@router.post("/staff-roles")
async def grant_role(body: RoleGrantBody, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    await staff.grant(db, user, body.user_id, body.role)
    await ledger.audit(db, None, "staff_role_granted", user.id, {"user": str(body.user_id), "role": body.role})
    return {"granted": True}


@router.delete("/staff-roles/{user_id}/{role}")
async def revoke_role(user_id: uuid.UUID, role: str, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    await staff.revoke(db, user_id, role)
    await ledger.audit(db, None, "staff_role_revoked", user.id, {"user": str(user_id), "role": role})
    return {"revoked": True}


@router.get("/directors")
async def directors(user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    """The directors who can start and approve a bank transfer."""
    from app.models.user import UserRole
    rows = (await db.execute(select(User.id, User.full_name).where(User.role == UserRole.DIRECTOR).order_by(User.full_name))).all()
    return {"directors": [{"id": str(i), "name": n} for i, n in rows]}


@router.get("/pilot-users")
async def pilot_users(user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(MgPilotUser, User.full_name, User.phone_number).join(User, User.id == MgPilotUser.user_id))).all()
    return {"users": [{"user_id": str(p.user_id), "name": n, "phone": ph} for p, n, ph in rows]}


class DaysBody(BaseModel):
    days: int = Field(ge=1, le=pilot_tools.MAX_STEP_DAYS)


class ResetBody(BaseModel):
    confirm: str = Field(max_length=20)


@router.get("/pilot-tools")
async def pilot_tools_status(user: DirectorOnly, rules: Rules = R, db: AsyncSession = Depends(get_db)):
    return await pilot_tools.status(db, rules)


@router.post("/pilot-tools/advance")
async def pilot_tools_advance(body: DaysBody, user: DirectorOnly, rules: Rules = R, db: AsyncSession = Depends(get_db)):
    return await pilot_tools.advance(db, rules, user.id, body.days)


@router.post("/pilot-tools/reset")
async def pilot_tools_reset(body: ResetBody, user: DirectorOnly, rules: Rules = R, db: AsyncSession = Depends(get_db)):
    return await pilot_tools.reset(db, rules, user.id, body.confirm)


@router.get("/pilot-users/search")
async def search_pilot_candidates(user: DirectorOnly, q: str = Query(..., min_length=2, max_length=60), db: AsyncSession = Depends(get_db)):
    """Find a customer to add to the pilot. Customers only, at most 15 rows, and only the three fields the screen needs."""
    from sqlalchemy import or_
    from app.models.user import UserRole
    like = f"%{q.strip()}%"
    rows = (await db.execute(select(User.id, User.full_name, User.phone_number)
                             .where(User.role == UserRole.CUSTOMER, or_(User.full_name.ilike(like), User.phone_number.ilike(like)))
                             .order_by(User.full_name).limit(15))).all()
    return {"users": [{"user_id": str(i), "name": n, "phone": ph} for i, n, ph in rows]}


@router.post("/pilot-users")
async def add_pilot(body: PilotBody, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    if await db.get(MgPilotUser, body.user_id) is None:
        db.add(MgPilotUser(user_id=body.user_id, added_by=user.id))
    return {"added": True}


@router.delete("/pilot-users/{user_id}")
async def remove_pilot(user_id: uuid.UUID, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    row = await db.get(MgPilotUser, user_id)
    if row is not None:
        await db.delete(row)
    return {"removed": True}


# ── withdrawals: director steps ────────────────────────────────────────────────────────────────────
@router.get("/withdrawals/{wid}")
async def staff_withdrawal(wid: uuid.UUID, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return await W.detail(db, await W.get(db, wid), staff_view=True)


@router.get("/withdrawals/{wid}/payout-account")
async def payout_account(wid: uuid.UUID, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """The full account to pay. Only the director who claimed the payment can open it; each look is recorded."""
    return await W.payout_account(db, user, wid)


@router.post("/withdrawals/{wid}/director-decision")
async def director_decision(wid: uuid.UUID, body: DirDecisionBody, user: DirectorOnly, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.director_decide(db, rules, user, wid, body.approve, body.reason, body.auth)


@router.post("/withdrawals/{wid}/claim")
async def claim(wid: uuid.UUID, user: DirectorOnly, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.claim(db, rules, user, wid)


@router.post("/withdrawals/{wid}/paid")
async def mark_paid(wid: uuid.UUID, body: PaidBody, user: DirectorOnly, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.mark_paid(db, rules, user, wid, bank_reference=body.bank_reference, payment_details=body.payment_details, proof_ref=body.proof_ref,
                             transfer_initiator_id=body.transfer_initiator_id, transfer_approver_id=body.transfer_approver_id, auth=body.auth)


@router.post("/withdrawals/{wid}/pay-wallet")
async def pay_wallet(wid: uuid.UUID, body: AuthOnly, user: DirectorOnly, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.pay_to_wallet(db, rules, user, wid, body.auth)


@router.post("/withdrawals/{wid}/reassign")
async def reassign(wid: uuid.UUID, body: ReassignBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.reassign(db, rules, user, wid, body.new_director_id, body.reason)


@router.post("/withdrawals/{wid}/cancel")
async def staff_cancel(wid: uuid.UUID, body: ReasonBody, user: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await W.cancel(db, user, wid, body.reason, as_staff=True)


@router.post("/exceptions/{exception_id}/decision")
async def exception_decision(exception_id: uuid.UUID, body: DecideBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.decide_exception(db, rules, user, exception_id, body.approve, body.reason)


@router.post("/disputes/{dispute_id}/resolve")
async def resolve_dispute(dispute_id: uuid.UUID, body: ResolveBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.resolve_dispute(db, rules, user, dispute_id, body.outcome, body.note)


# ── payout accounts ────────────────────────────────────────────────────────────────────────────────
@router.post("/beneficiaries/{bid}/review")
async def review_account(bid: uuid.UUID, body: ReviewBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    b = await db.get(MgBeneficiary, bid)
    if b is None:
        raise GroupError("Account not found", 404)
    return beneficiaries.as_dict(await beneficiaries.review(db, rules, user, b, body.approve, body.note), full=True)


@router.post("/beneficiaries/{bid}/second-approval")
async def second_account_approval(bid: uuid.UUID, body: ReviewBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    b = await db.get(MgBeneficiary, bid)
    if b is None:
        raise GroupError("Account not found", 404)
    return beneficiaries.as_dict(await beneficiaries.second_approval(db, rules, user, b, body.approve, body.note), full=True)


# ── treasury ───────────────────────────────────────────────────────────────────────────────────────
@router.get("/treasury/position")
async def position(user: DirectorOrAdmin, live: bool = False, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await treasury.position(db, rules, not live)


@router.get("/treasury/sweeps")
async def sweeps(user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    from app.groups.models import MgSweep
    return {"sweeps": [treasury.sweep_dict(s) for s in (await db.execute(select(MgSweep).order_by(MgSweep.created_at.desc()).limit(100))).scalars().all()]}


@router.post("/treasury/sweeps")
async def record_sweep(body: SweepBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return treasury.sweep_dict(await treasury.record_sweep(db, rules, user, direction=body.direction, amount_kobo=body.amount_kobo, transfer_date=body.transfer_date,
                                                           reference=body.reference, proof_ref=body.proof_ref, note=body.note))


@router.post("/treasury/sweeps/{sweep_id}/confirm")
async def confirm_sweep(sweep_id: uuid.UUID, body: ConfirmSweepBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return treasury.sweep_dict(await treasury.confirm_sweep(db, rules, user, sweep_id, body.received, body.note))


@router.post("/treasury/bank-check")
async def bank_check(body: ReconBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await treasury.record_bank_recon(db, rules, user, body.as_of, body.actual_kobo, body.note)


@router.post("/treasury/settle-fees")
async def settle_fees(body: SettleBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await treasury.settle_fees(db, rules, user, body.approver_id, period_label=body.period_label, reference=body.reference, proof_ref=body.proof_ref, note=body.note)


@router.get("/treasury/revenue")
async def revenue(user: DirectorOrAdmin, live: bool = False, db: AsyncSession = Depends(get_db)):
    return await treasury.revenue(db, not live)


@router.post("/treasury/day-close")
async def day_close(body: DayCloseBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await treasury.day_close(db, rules, user, body.closing_date)


# ── freezes, corrections, takeover, flags, scheduled run ───────────────────────────────────────────
@router.get("/freezes")
async def freezes(user: DirectorOrAdmin, open_only: bool = True, db: AsyncSession = Depends(get_db)):
    return {"freezes": await admin.list_freezes(db, open_only)}


@router.post("/groups/{group_id}/freeze")
async def freeze(group_id: uuid.UUID, body: FreezeBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await admin.freeze_group(db, rules, user, group_id, scope=body.scope, reason=body.reason, evidence=body.evidence, actions_taken=body.actions_taken)


@router.post("/freezes/{freeze_id}/update")
async def freeze_update(freeze_id: uuid.UUID, body: FreezeUpdateBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return await admin.freeze_update(db, user, freeze_id, body.actions_taken, body.tell_members)


@router.post("/freezes/{freeze_id}/lift")
async def lift(freeze_id: uuid.UUID, body: ReasonBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return await admin.lift_freeze(db, user, freeze_id, body.reason)


@router.post("/groups/{group_id}/adjustments")
async def propose_adjustment(group_id: uuid.UUID, body: AdjustBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await admin.propose_adjustment(db, rules, user, group_id, delta_kobo=body.delta_kobo, reason=body.reason, member_user_id=body.member_user_id, asset_bucket=body.asset_bucket)


@router.post("/adjustments/{adjustment_id}/decision")
async def decide_adjustment(adjustment_id: uuid.UUID, body: AdjustDecideBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return await admin.decide_adjustment(db, user, adjustment_id, body.approve, body.reason, body.asset_bucket)


@router.post("/groups/{group_id}/assign-admin")
async def assign_admin(group_id: uuid.UUID, body: AssignAdminBody, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    return await admin.assign_admin(db, user, group_id, body.new_admin_user_id, evidence=body.evidence, reason=body.reason)


@router.post("/flags/{flag_id}/review")
async def review_flag(flag_id: uuid.UUID, user: DirectorOrAdmin, db: AsyncSession = Depends(get_db)):
    from datetime import datetime, timezone
    f = await db.get(MgFlag, flag_id)
    if f is None:
        raise GroupError("Flag not found", 404)
    f.status, f.reviewed_by, f.reviewed_at = "reviewed", user.id, datetime.now(timezone.utc)
    return {"reviewed": True}


@router.post("/run-daily")
async def run_daily(user: DirectorOnly, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await admin.run_daily(db, rules)

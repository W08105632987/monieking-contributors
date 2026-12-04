"""MonieKing Groups: endpoints for members, officers and group admins."""
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.coop.safety import AuthBody
from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.groups import admin, beneficiaries, ledger, logic, payments, service, withdrawals as W
from app.groups.errors import GroupError
from app.groups.models import MgBeneficiary, MgGroup, MgMember, MgWithdrawal
from app.groups.settings_store import Rules, load_rules
from app.models.user import User

router = APIRouter(prefix="/groups", tags=["groups"])


async def _rules(db: AsyncSession = Depends(get_db)) -> Rules:
    return await load_rules(db)


R = Depends(_rules)


# ── bodies ─────────────────────────────────────────────────────────────────────────────────────────
class CreateGroupBody(BaseModel):
    name: str = Field(min_length=3, max_length=120)
    description: Optional[str] = None
    purpose: Optional[str] = None
    category: str = "community"
    group_type: str = "target"
    member_limit: Optional[int] = None
    amount_visibility: str = "officers"
    exit_policy_text: Optional[str] = None
    exit_charge_bps: int = 0


class UpdateGroupBody(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    purpose: Optional[str] = None
    category: Optional[str] = None
    member_limit: Optional[int] = None
    amount_visibility: Optional[str] = None
    exit_policy_text: Optional[str] = None
    exit_charge_bps: Optional[int] = None


class PlanBody(BaseModel):
    amount_kobo: int = Field(gt=0)
    frequency: str
    start_date: date
    cycles_count: Optional[int] = Field(default=None, ge=1, le=800)
    end_date: Optional[date] = None
    target_kobo: int = Field(gt=0)
    grace_days: int = Field(default=0, ge=0, le=60)
    allow_partial: bool = False
    allow_overpay: bool = True


class ActivateBody(BaseModel):
    acknowledge_warnings: bool = False


class DigestBody(BaseModel):
    digest: str


class RemindBody(BaseModel):
    user_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)   # empty = everyone who is due or overdue
    channel: str = Field(default="app", pattern="^(app|email|both)$")
    message: Optional[str] = Field(default=None, max_length=300)


class InviteBody(BaseModel):
    phone: Optional[str] = None
    as_link: bool = False
    max_uses: int = Field(default=1, ge=1, le=200)


class JoinBody(BaseModel):
    token: str
    digest: str


class RoleBody(BaseModel):
    role: str


class StatusBody(BaseModel):
    status: str
    reason: Optional[str] = None


class AutoPayBody(BaseModel):
    on: bool


class PayBody(BaseModel):
    amount_kobo: int = Field(gt=0)
    auth: Optional[AuthBody] = None


class PlanChangeBody(BaseModel):
    changes: dict
    reason: str


class DecisionBody(BaseModel):
    approve: bool
    reason: Optional[str] = None
    auth: Optional[AuthBody] = None


class BeneficiaryBody(BaseModel):
    kind: str
    bank_code: str
    bank_name: str
    account_number: str
    owner_user_id: Optional[uuid.UUID] = None
    documents: list[str] = []


class ObjectBody(BaseModel):
    reason: str


class WithdrawalBody(BaseModel):
    amount_kobo: int = Field(gt=0)
    purpose: str = Field(min_length=3, max_length=300)
    beneficiary_id: uuid.UUID
    supporting: list[str] = []
    auth: Optional[AuthBody] = None


class PreviewBody(BaseModel):
    amount_kobo: int = Field(gt=0)
    kind: str = "withdrawal"


class EditBody(BaseModel):
    amount_kobo: Optional[int] = Field(default=None, gt=0)
    purpose: Optional[str] = None
    beneficiary_id: Optional[uuid.UUID] = None
    auth: Optional[AuthBody] = None


class ReasonBody(BaseModel):
    reason: str


class ExitBody(BaseModel):
    destination: Optional[str] = None
    beneficiary_id: Optional[uuid.UUID] = None
    auth: Optional[AuthBody] = None


class CloseBody(BaseModel):
    reason: str
    auth: Optional[AuthBody] = None


class AttachBody(BaseModel):
    beneficiary_id: uuid.UUID


class SmsBody(BaseModel):
    enabled: bool
    accepted_fee_kobo: Optional[int] = None


class PremiumBody(BaseModel):
    auth: Optional[AuthBody] = None


# ── helpers ────────────────────────────────────────────────────────────────────────────────────────
async def _my(db: AsyncSession, group_id: uuid.UUID, user: User) -> tuple[MgGroup, MgMember]:
    g = await service.get_group(db, group_id)
    return g, await service.require_member(db, g.id, user)


# ── the person's own groups, and what the rules are ───────────────────────────────────────────────
@router.get("/config")
async def public_config(user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    """What a person is told before they start: charges, limits and whether they may create a group."""
    can_create, why = True, None
    try:
        await service.can_create(db, rules, user)
    except GroupError as e:
        can_create, why = False, e.message
    access = await service.has_access(db, rules, user)
    return {"enabled": rules.get("groups_enabled"), "access": access, "pilot_only": bool(rules.get("pilot_only")), "test_money_only": not rules.live, "can_create": can_create, "why_not": why,
            "withdrawal_fee_bps": rules.get("withdrawal_fee_bps"), "contribution_fee_mode": rules.get("contribution_fee_mode"), "contribution_fee_bps": rules.get("contribution_fee_bps"),
            "contribution_fee_flat_kobo": rules.get("contribution_fee_flat_kobo"), "max_members": rules.get("max_members"), "max_group_balance_kobo": rules.get("max_group_balance_kobo"),
            "grace_days_max": rules.get("grace_days_max"), "min_contribution_kobo": rules.get("min_contribution_kobo"), "premium_annual_price_kobo": rules.get("premium_annual_price_kobo"),
            "rotation_enabled": rules.get("rotation_enabled"), "refund_destination": rules.get("refund_destination"), "auto_pay_enabled": rules.get("auto_pay_enabled"),
            "categories": list(service.CATEGORIES), "min_officers": rules.get("min_officers"), "group_approvals_required": rules.get("group_approvals_required")}


@router.get("/mine")
async def my_groups(user: CurrentUser, db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(MgGroup, MgMember).join(MgMember, MgMember.group_id == MgGroup.id)
                             .where(MgMember.user_id == user.id, MgMember.status.in_(("active", "suspended"))).order_by(MgGroup.created_at.desc()))).all()
    out = []
    for g, m in rows:
        out.append({"id": str(g.id), "group_no": g.group_no, "name": g.name, "status": g.status, "tier": g.tier, "is_test": g.is_test, "my_role": m.role, "my_status": m.status,
                    "balance_kobo": await ledger.balance(db, g.id) if (m.role in service.OFFICER_ROLES or g.amount_visibility == "members") else None})
    return {"groups": out}


@router.post("")
async def create_group(body: CreateGroupBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g = await service.create_group(db, rules, user, body.model_dump())
    return {"id": str(g.id), "group_no": g.group_no, "status": g.status, "is_test": g.is_test}


@router.get("/join/preview")
async def preview_invite(token: str, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    """Everything a person must read before joining: the plan, the exit and refund terms, the charges. They accept it by joining."""
    return await service.preview_invite(db, rules, token)


@router.post("/join")
async def join(body: JoinBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    m = await service.accept_invite(db, rules, user, body.token, body.digest)
    return {"group_id": str(m.group_id), "role": m.role}


@router.get("/sms")
async def sms_status(user: CurrentUser, db: AsyncSession = Depends(get_db)):
    return await admin.sms_status(db, user)


@router.post("/sms")
async def sms_set(body: SmsBody, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    return await admin.set_sms(db, user, body.enabled, body.accepted_fee_kobo)


@router.get("/receipts/{reference}")
async def receipt(reference: str, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    return await payments.receipt(db, user, reference)


@router.get("/withdrawals/{wid}")
async def withdrawal_detail(wid: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    w = await W.get(db, wid)
    m = await service.get_member(db, w.group_id, user.id)
    if m is None:
        raise GroupError("Withdrawal not found", 404)
    return await W.detail(db, w)


@router.post("/withdrawals/{wid}/approve")
async def group_decide(wid: uuid.UUID, body: DecisionBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.group_decide(db, rules, user, wid, body.approve, body.reason, body.auth)


@router.post("/withdrawals/{wid}/edit")
async def edit_withdrawal(wid: uuid.UUID, body: EditBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.edit_request(db, rules, user, wid, amount_kobo=body.amount_kobo, purpose=body.purpose, beneficiary_id=body.beneficiary_id, auth=body.auth)


@router.post("/withdrawals/{wid}/cancel")
async def cancel_withdrawal(wid: uuid.UUID, body: ReasonBody, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    return await W.cancel(db, user, wid, body.reason)


@router.post("/withdrawals/{wid}/confirm")
async def confirm_withdrawal(wid: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    return await W.confirm_receipt(db, user, wid)


@router.post("/withdrawals/{wid}/dispute")
async def dispute_withdrawal(wid: uuid.UUID, body: ReasonBody, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    return await W.raise_dispute(db, user, wid, body.reason)


@router.post("/withdrawals/{wid}/beneficiary")
async def attach_beneficiary(wid: uuid.UUID, body: AttachBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.attach_beneficiary(db, rules, user, wid, body.beneficiary_id)


@router.delete("/invites/{invite_id}")
async def revoke_invite(invite_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    from app.groups.models import MgInvite
    inv = await db.get(MgInvite, invite_id)
    if inv is None:
        raise GroupError("Invitation not found", 404)
    m = await service.require_member(db, inv.group_id, user, service.OFFICER_ROLES)
    await service.revoke_invite(db, m, invite_id)
    return {"revoked": True}


# ── one group ──────────────────────────────────────────────────────────────────────────────────────
@router.get("/{group_id}")
async def group_dashboard(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    return await service.dashboard(db, rules, g, m)


@router.patch("/{group_id}")
async def edit_group(group_id: uuid.UUID, body: UpdateGroupBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    g = await service.update_group(db, rules, m, g, body.model_dump(exclude_none=True))
    return {"id": str(g.id), "terms_version": g.terms_version}


@router.get("/{group_id}/terms")
async def group_terms(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    t = await service.terms_for(db, rules, g)
    return {**t, "accepted": await service.has_accepted(db, g.id, user.id, t["digest"])}


@router.post("/{group_id}/terms/accept")
async def accept_terms(group_id: uuid.UUID, body: DigestBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, _ = await _my(db, group_id, user)
    await service.accept_terms(db, rules, user, g, body.digest)
    return {"accepted": True}


@router.get("/{group_id}/readiness")
async def readiness(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    return await service.readiness(db, rules, g)


@router.get("/{group_id}/plan")
async def get_plan(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, _ = await _my(db, group_id, user)
    p = await service.active_plan(db, g.id) or await service.draft_plan(db, g.id)
    return {"plan": service._plan_dict(p) if p else None, "warnings": await service.plan_check(db, rules, g, p) if p else []}


@router.put("/{group_id}/plan")
async def save_plan(group_id: uuid.UUID, body: PlanBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    return await service.save_plan(db, rules, m, g, body.model_dump(mode="json"))


@router.post("/{group_id}/activate")
async def activate(group_id: uuid.UUID, body: ActivateBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    g = await service.activate_group(db, rules, m, g, body.acknowledge_warnings)
    return {"id": str(g.id), "status": g.status}


@router.get("/{group_id}/members")
async def members(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    g, m = await _my(db, group_id, user)
    return {"members": await service.member_list(db, g, m)}


@router.post("/{group_id}/remind")
async def remind_unpaid(group_id: uuid.UUID, body: RemindBody, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    """A group admin or officer nudges members who have not paid: in-app, by email, or both. Limited so it cannot be used to spam."""
    from datetime import datetime, timedelta, timezone
    from app.groups.models import MgAudit
    from app.groups.notify import tell
    from sqlalchemy import func as sa_func
    g, m = await _my(db, group_id, user)
    if m.role not in service.OFFICER_ROLES:
        raise GroupError("Only the group admin or an officer can send reminders", 403, "wrong_role")
    if g.status != "active":
        raise GroupError("Reminders can be sent once the group is active", 409, "group_not_active")
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    sent_recently = int((await db.execute(select(sa_func.count()).select_from(MgAudit).where(MgAudit.group_id == g.id, MgAudit.action == "payment_reminder", MgAudit.created_at > since))).scalar_one())
    if sent_recently >= 5:
        raise GroupError("Reminders were sent a few minutes ago. Please wait before sending more.", 429, "reminder_limit")
    rows = await service.member_list(db, g, m)
    due = {r["user_id"]: r for r in rows if r.get("payment_status") in ("not_paid", "overdue") and r["status"] == "active"}
    wanted = {str(u) for u in body.user_ids}
    targets = [due[u] for u in (wanted & set(due))] if wanted else list(due.values())
    targets = [t for t in targets if t["user_id"] != str(user.id)][:200]
    if not targets:
        return {"sent": 0, "emailed": 0, "message": "Nobody is waiting to pay."}
    text = (body.message or "").strip() or f"A friendly reminder: your contribution to {g.name} is due. Please pay it from the group page."
    ids = [uuid.UUID(t["user_id"]) for t in targets]
    if body.channel in ("app", "both"):
        await tell(db, ids, f"Contribution reminder: {g.name}", text, group_id=g.id)
    emailed = 0
    if body.channel in ("email", "both"):
        from app.integrations.email_sender import send_email
        users = (await db.execute(select(User).where(User.id.in_(ids)))).scalars().all()
        for u in users:
            if u.email and u.email_verified_at:
                try:
                    if await send_email(to=[u.email], subject=f"Contribution reminder: {g.name}", body=text, automated=True):
                        emailed += 1
                except Exception:
                    pass
    await ledger.audit(db, g.id, "payment_reminder", user.id, {"count": len(ids), "channel": body.channel})
    return {"sent": len(ids), "emailed": emailed, "message": f"Reminder sent to {len(ids)} member{'s' if len(ids) != 1 else ''}."}


@router.post("/{group_id}/invites")
async def invite(group_id: uuid.UUID, body: InviteBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    return await service.create_invite(db, rules, m, g, phone=body.phone, max_uses=body.max_uses, as_link=body.as_link or not body.phone)


@router.post("/{group_id}/members/{user_id}/role")
async def set_role(group_id: uuid.UUID, user_id: uuid.UUID, body: RoleBody, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    g, m = await _my(db, group_id, user)
    t = await service.set_role(db, m, g, user_id, body.role)
    return {"user_id": str(t.user_id), "role": t.role}


@router.post("/{group_id}/members/{user_id}/status")
async def set_member_status(group_id: uuid.UUID, user_id: uuid.UUID, body: StatusBody, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    g, m = await _my(db, group_id, user)
    t = await service.set_member_status(db, m, g, user_id, body.status, body.reason)
    return {"user_id": str(t.user_id), "status": t.status}


@router.post("/{group_id}/auto-pay")
async def auto_pay(group_id: uuid.UUID, body: AutoPayBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    m = await service.set_auto_pay(db, rules, m, body.on)
    return {"auto_pay": m.auto_pay}


# ── paying in ──────────────────────────────────────────────────────────────────────────────────────
@router.post("/{group_id}/pay/quote")
async def pay_quote(group_id: uuid.UUID, body: PayBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await payments.quote(db, rules, user, group_id, body.amount_kobo)


@router.post("/{group_id}/pay")
async def pay(group_id: uuid.UUID, body: PayBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R,
              idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
    return await payments.contribute(db, rules, user, group_id, body.amount_kobo, auth=body.auth, idempotency_key=idempotency_key)


@router.get("/{group_id}/plan-changes")
async def list_plan_changes(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    from app.groups.models import MgPlanChange, MgPlanChangeApproval
    g, m = await _my(db, group_id, user)
    rows = (await db.execute(select(MgPlanChange).where(MgPlanChange.group_id == g.id).order_by(MgPlanChange.created_at.desc()).limit(20))).scalars().all()
    out = []
    for c in rows:
        votes = (await db.execute(select(MgPlanChangeApproval).where(MgPlanChangeApproval.change_id == c.id))).scalars().all()
        out.append({"id": str(c.id), "status": c.status, "proposal": c.proposal, "reason": c.reason, "effective_cycle_no": c.effective_cycle_no, "proposed_by_me": c.proposed_by == user.id,
                    "approvals": sum(1 for v in votes if v.decision == "approve"), "i_voted": any(v.approver_id == user.id for v in votes), "created_at": c.created_at.isoformat()})
    return {"changes": out}


@router.post("/{group_id}/plan-changes")
async def propose_change(group_id: uuid.UUID, body: PlanChangeBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    ch = await service.propose_plan_change(db, rules, m, g, body.changes, body.reason)
    return {"id": str(ch.id), "status": ch.status, "effective_cycle_no": ch.effective_cycle_no, "proposal": ch.proposal}


@router.post("/{group_id}/plan-changes/{change_id}/decision")
async def decide_change(group_id: uuid.UUID, change_id: uuid.UUID, body: DecisionBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, m = await _my(db, group_id, user)
    ch = await service.decide_plan_change(db, rules, m, g, change_id, body.approve)
    return {"id": str(ch.id), "status": ch.status}


# ── records ────────────────────────────────────────────────────────────────────────────────────────
@router.get("/{group_id}/ledger")
async def group_ledger(group_id: uuid.UUID, user: CurrentUser, limit: int = Query(100, le=500), before_id: Optional[int] = None, db: AsyncSession = Depends(get_db)):
    g, m = await _my(db, group_id, user)
    if m.role not in service.OFFICER_ROLES and g.amount_visibility != "members":
        raise GroupError("Only officers can see the group's full ledger. You can see your own statement.", 403)
    return {"balance_kobo": await ledger.balance(db, g.id), "entries": await admin.ledger_page(db, g.id, limit=limit, before_id=before_id)}


@router.get("/{group_id}/ledger.csv", response_class=PlainTextResponse)
async def group_ledger_csv(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    g, m = await _my(db, group_id, user)
    if m.role not in service.OFFICER_ROLES:
        raise GroupError("Only officers can download the ledger", 403)
    rows = await admin.ledger_page(db, g.id, limit=500)
    return PlainTextResponse(admin.to_csv(rows, ["id", "at", "type", "amount_kobo", "balance_after_kobo", "reference", "member", "note"]),
                             headers={"Content-Disposition": f'attachment; filename="{g.group_no}-ledger.csv"'})


@router.get("/{group_id}/statement")
async def my_statement(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    """Always free, for every member, whatever package the group is on."""
    return await admin.member_statement(db, user, group_id)


@router.get("/{group_id}/statement.csv", response_class=PlainTextResponse)
async def my_statement_csv(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    st = await admin.member_statement(db, user, group_id)
    return PlainTextResponse(admin.to_csv(st["entries"], ["at", "type", "amount_kobo", "balance_after_kobo", "reference", "note"]),
                             headers={"Content-Disposition": f'attachment; filename="{st["group_no"]}-my-statement.csv"'})


@router.get("/{group_id}/statement.pdf")
async def my_statement_pdf(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    """The same statement, laid out as a PDF a member can keep or share. Free for every member."""
    from app.groups import statement_pdf
    st = await admin.member_statement(db, user, group_id)
    return Response(statement_pdf.build_statement_pdf(st, is_test=bool(st.get("is_test"))), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{st["group_no"]}-my-statement.pdf"'})


# ── payout accounts ────────────────────────────────────────────────────────────────────────────────
@router.get("/{group_id}/beneficiaries")
async def list_beneficiaries(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    g, m = await _my(db, group_id, user)
    rows = await beneficiaries.for_group(db, g.id, include_member=True)
    shown = [b for b in rows if b.kind != "member_account" or b.owner_user_id == user.id]
    return {"beneficiaries": [beneficiaries.as_dict(b) for b in shown]}


@router.post("/{group_id}/beneficiaries")
async def add_beneficiary(group_id: uuid.UUID, body: BeneficiaryBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g = await service.get_group(db, group_id)
    b = await beneficiaries.submit(db, rules, user, g, body.model_dump(mode="json"))
    return beneficiaries.as_dict(b)


@router.post("/{group_id}/beneficiaries/{bid}/object")
async def object_beneficiary(group_id: uuid.UUID, bid: uuid.UUID, body: ObjectBody, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    g = await service.get_group(db, group_id)
    b = await db.get(MgBeneficiary, bid)
    if b is None:
        raise GroupError("Account not found", 404)
    return beneficiaries.as_dict(await beneficiaries.object_to(db, user, g, b, body.reason))


# ── withdrawals, exits and closing ─────────────────────────────────────────────────────────────────
@router.get("/{group_id}/withdrawals")
async def list_withdrawals(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db)):
    g, m = await _my(db, group_id, user)
    return {"withdrawals": await W.list_for_group(db, g.id), "available_kobo": await ledger.available(db, g.id)}


@router.post("/{group_id}/withdrawals/preview")
async def withdrawal_preview(group_id: uuid.UUID, body: PreviewBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    g, _ = await _my(db, group_id, user)
    return await W.preview(db, rules, g, body.kind, body.amount_kobo)


@router.post("/{group_id}/withdrawals")
async def request_withdrawal(group_id: uuid.UUID, body: WithdrawalBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R,
                             idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
    return await W.request_withdrawal(db, rules, user, group_id, amount_kobo=body.amount_kobo, purpose=body.purpose, beneficiary_id=body.beneficiary_id,
                                      supporting=body.supporting, auth=body.auth, idempotency_key=idempotency_key)


@router.get("/{group_id}/exit/quote")
async def exit_quote(group_id: uuid.UUID, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.exit_quote(db, rules, user, group_id)


@router.post("/{group_id}/exit")
async def request_exit(group_id: uuid.UUID, body: ExitBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.request_exit(db, rules, user, group_id, destination=body.destination, beneficiary_id=body.beneficiary_id, auth=body.auth)


@router.post("/{group_id}/close")
async def close_group(group_id: uuid.UUID, body: CloseBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R):
    return await W.start_closure(db, rules, user, group_id, body.reason, body.auth)


@router.post("/{group_id}/premium")
async def buy_premium(group_id: uuid.UUID, body: PremiumBody, user: CurrentUser, db: AsyncSession = Depends(get_db), rules: Rules = R,
                      idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
    return await admin.buy_premium(db, rules, user, group_id, auth=body.auth, idempotency_key=idempotency_key)

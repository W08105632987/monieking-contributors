"""Groups, members, invitations, terms, plans, cycles and the dashboard."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups import ledger, logic, staff
from app.groups.errors import GroupError
from app.groups.models import (MgCycle, MgGroup, MgInvite, MgMember, MgObligation, MgPilotUser, MgPlan, MgPlanChange,
                               MgPlanChangeApproval, MgSubscription, MgTermsAcceptance)
from app.groups.notify import tell
from app.groups.settings_store import Rules
from app.models.user import User

OFFICER_ROLES = ("admin", "officer")
CATEGORIES = ("family", "cooperative", "association", "business", "community", "church_mosque", "school", "project", "other")
CHANGEABLE = ("amount_kobo", "target_kobo", "grace_days", "allow_partial", "allow_overpay")


_CLOCK_OFFSET_DAYS = 0


def set_clock_offset(days: int) -> None:
    """Set by load_rules on every request and job: the practice clock, always 0 when real money is on."""
    global _CLOCK_OFFSET_DAYS
    _CLOCK_OFFSET_DAYS = max(0, int(days))


def today_utc() -> date:
    return (datetime.now(timezone.utc) + timedelta(days=_CLOCK_OFFSET_DAYS)).date()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ── lookups and permissions ────────────────────────────────────────────────────────────────────────
async def get_group(db: AsyncSession, group_id, lock: bool = False) -> MgGroup:
    q = select(MgGroup).where(MgGroup.id == group_id)
    if lock:
        q = q.with_for_update()
    g = (await db.execute(q)).scalar_one_or_none()
    if g is None:
        raise GroupError("Group not found", 404, "not_found")
    return g


async def get_member(db: AsyncSession, group_id, user_id, *, active_only: bool = True) -> MgMember | None:
    q = select(MgMember).where(MgMember.group_id == group_id, MgMember.user_id == user_id)
    if active_only:
        q = q.where(MgMember.status.in_(("active", "suspended")))
    return (await db.execute(q)).scalar_one_or_none()


async def require_member(db: AsyncSession, group_id, user, roles: tuple[str, ...] | None = None) -> MgMember:
    m = await get_member(db, group_id, user.id)
    if m is None:
        raise GroupError("You are not a member of this group", 403, "not_member")
    if roles and m.role not in roles:
        raise GroupError("You do not have the role needed for this", 403, "wrong_role")
    return m


async def active_plan(db: AsyncSession, group_id) -> MgPlan | None:
    return (await db.execute(select(MgPlan).where(MgPlan.group_id == group_id, MgPlan.status == "active"))).scalar_one_or_none()


async def draft_plan(db: AsyncSession, group_id) -> MgPlan | None:
    return (await db.execute(select(MgPlan).where(MgPlan.group_id == group_id, MgPlan.status == "draft"))).scalar_one_or_none()


async def active_member_count(db: AsyncSession, group_id) -> int:
    return int((await db.execute(select(func.count()).select_from(MgMember).where(MgMember.group_id == group_id, MgMember.status.in_(("active", "suspended"))))).scalar_one())


def member_cap(rules: Rules, group: MgGroup) -> int:
    tier_cap = rules.get("premium_max_members") if group.tier == "premium" else rules.get("free_max_members")
    return min(group.member_limit, rules.get("max_members"), tier_cap)


def feature_open(rules: Rules) -> None:
    if not rules.get("groups_enabled"):
        raise GroupError("MonieKing Groups is not open yet", 403, "groups_off")


# ── creating a group ───────────────────────────────────────────────────────────────────────────────
async def can_create(db: AsyncSession, rules: Rules, user) -> None:
    feature_open(rules)
    if staff.is_staff_user(user):
        raise GroupError("MonieKing staff can join groups as ordinary members but cannot create or run one", 403, "staff_cannot_create")
    if not (getattr(user, "nin_linked", False) or getattr(user, "bvn_linked", False)):
        raise GroupError("Please complete your identity verification (NIN or BVN) before creating a group", 403, "kyc_required")
    if rules.get("pilot_only"):
        if await db.get(MgPilotUser, user.id) is None:
            raise GroupError("Groups are in a limited pilot and you are not on the pilot list yet", 403, "not_in_pilot")
        n = int((await db.execute(select(func.count()).select_from(MgGroup).where(MgGroup.status != "closed"))).scalar_one())
        if n >= rules.get("max_pilot_groups"):
            raise GroupError("The pilot already has the most groups it allows", 409, "pilot_full")


async def has_access(db: AsyncSession, rules: Rules, user) -> bool:
    """Whether this person is shown MonieKing Groups (the dashboard banner and the entry screen).
    Switched off: nobody. Pilot on: only pilot testers, plus anyone already in a group (so an invited member never loses sight of their group).
    Pilot off (live for everyone): every customer."""
    if not rules.get("groups_enabled"):
        return False
    if not rules.get("pilot_only"):
        return True
    if await db.get(MgPilotUser, user.id) is not None:
        return True
    n = (await db.execute(select(func.count()).select_from(MgMember).where(MgMember.user_id == user.id, MgMember.status.in_(("active", "suspended"))))).scalar_one()
    return int(n) > 0


async def _new_group_no(db: AsyncSession) -> str:
    for _ in range(20):
        no = f"MG-{secrets.randbelow(900000) + 100000}"
        if (await db.execute(select(MgGroup.id).where(MgGroup.group_no == no))).first() is None:
            return no
    raise GroupError("Could not make a group number, please try again", 503)


def _clean(s, n: int) -> str:
    return (s or "").strip()[:n]


async def create_group(db: AsyncSession, rules: Rules, user, data: dict) -> MgGroup:
    await can_create(db, rules, user)
    name = _clean(data.get("name"), 120)
    if len(name) < 3:
        raise GroupError("Give the group a name (at least 3 letters)")
    gtype = data.get("group_type", "target")
    if gtype == "rotational" and not rules.get("rotation_enabled"):
        raise GroupError("Rotational groups are not open yet", 403, "rotation_off")
    if gtype not in ("target", "rotational"):
        raise GroupError("Choose a target or rotational group")
    category = data.get("category", "community")
    if category not in CATEGORIES:
        raise GroupError("Choose one of the listed group categories")
    limit = int(data.get("member_limit") or rules.get("max_members"))
    if limit > rules.get("max_members"):
        raise GroupError(f"A group can have at most {rules.get('max_members')} members during the pilot", 400, "over_member_limit")
    if limit < 3:
        raise GroupError("A group needs room for at least 3 people (an admin and two officers)")
    vis = data.get("amount_visibility", "officers")
    if vis not in ("members", "officers"):
        raise GroupError("Choose who can see each member's amounts")
    exit_bps = int(data.get("exit_charge_bps") or 0)
    if not 0 <= exit_bps <= 2000:
        raise GroupError("The leaving charge must be between 0% and 20%")
    g = MgGroup(group_no=await _new_group_no(db), name=name, description=_clean(data.get("description"), 2000) or None,
                purpose=_clean(data.get("purpose"), 300) or None, category=category, group_type=gtype, status="draft",
                is_test=not rules.live, creator_id=user.id, member_limit=limit, amount_visibility=vis,
                exit_policy_text=_clean(data.get("exit_policy_text"), 4000) or None, exit_charge_bps=exit_bps)
    db.add(g)
    await db.flush()
    db.add(MgMember(group_id=g.id, user_id=user.id, role="admin", status="active"))
    db.add(MgSubscription(group_id=g.id, tier="free", status="active", starts_on=today_utc()))
    await ledger.audit(db, g.id, "group_created", user.id, {"name": name, "is_test": g.is_test})
    await db.flush()
    return g


async def update_group(db: AsyncSession, rules: Rules, actor_member: MgMember, group: MgGroup, data: dict) -> MgGroup:
    """Name, description and purpose can always be edited. Anything that changes the agreed terms only while the group is a draft."""
    if actor_member.role not in OFFICER_ROLES:
        raise GroupError("Only an officer can edit group details", 403)
    for f, n in (("name", 120), ("description", 2000), ("purpose", 300)):
        if f in data and data[f] is not None:
            setattr(group, f, _clean(data[f], n) or None)
    term_fields = ("exit_policy_text", "exit_charge_bps", "amount_visibility", "member_limit", "category")
    if any(k in data and data[k] is not None for k in term_fields):
        if group.status != "draft":
            raise GroupError("The agreed terms cannot be changed after the group is active", 409, "terms_locked")
        if actor_member.role != "admin":
            raise GroupError("Only the admin can change the group's terms", 403)
        if "exit_policy_text" in data:
            group.exit_policy_text = _clean(data["exit_policy_text"], 4000) or None
        if data.get("exit_charge_bps") is not None:
            if not 0 <= int(data["exit_charge_bps"]) <= 2000:
                raise GroupError("The leaving charge must be between 0% and 20%")
            group.exit_charge_bps = int(data["exit_charge_bps"])
        if data.get("amount_visibility"):
            if data["amount_visibility"] not in ("members", "officers"):
                raise GroupError("Choose who can see each member's amounts")
            group.amount_visibility = data["amount_visibility"]
        if data.get("member_limit"):
            lim = int(data["member_limit"])
            if lim < 3 or lim > rules.get("max_members"):
                raise GroupError(f"Member limit must be between 3 and {rules.get('max_members')}")
            group.member_limit = lim
        if data.get("category"):
            if data["category"] not in CATEGORIES:
                raise GroupError("Choose one of the listed group categories")
            group.category = data["category"]
        group.terms_version += 1
    await ledger.audit(db, group.id, "group_edited", actor_member.user_id, {k: v for k, v in data.items() if v is not None})
    await db.flush()
    return group


# ── terms the member must accept before joining or paying ─────────────────────────────────────────
async def terms_for(db: AsyncSession, rules: Rules, group: MgGroup) -> dict:
    plan = await active_plan(db, group.id) or await draft_plan(db, group.id)
    t = {"group_no": group.group_no, "name": group.name, "purpose": group.purpose, "terms_version": group.terms_version,
         "exit_policy_text": group.exit_policy_text, "exit_charge_bps": group.exit_charge_bps, "amount_visibility": group.amount_visibility,
         "withdrawal_fee_bps": rules.get("withdrawal_fee_bps"), "group_approvals_required": rules.get("group_approvals_required"),
         "first_withdrawal_wait_days": rules.get("first_withdrawal_wait_days"),
         "contribution_fee_mode": rules.get("contribution_fee_mode"), "contribution_fee_bps": rules.get("contribution_fee_bps"),
         "contribution_fee_flat_kobo": rules.get("contribution_fee_flat_kobo"),
         "plan": None if plan is None else {"amount_kobo": plan.amount_kobo, "frequency": plan.frequency, "start_date": plan.start_date.isoformat(),
                                             "cycles_count": plan.cycles_count, "end_date": plan.end_date.isoformat(), "target_kobo": plan.target_kobo,
                                             "grace_days": plan.grace_days, "allow_partial": plan.allow_partial, "allow_overpay": plan.allow_overpay}}
    return {"terms": t, "digest": logic.terms_digest(t)}


async def accept_terms(db: AsyncSession, rules: Rules, user, group: MgGroup, digest: str) -> None:
    cur = await terms_for(db, rules, group)
    if digest != cur["digest"]:
        raise GroupError("The group's terms have changed since you read them. Please read them again.", 409, "terms_changed", {"digest": cur["digest"]})
    exists = (await db.execute(select(MgTermsAcceptance.id).where(MgTermsAcceptance.group_id == group.id, MgTermsAcceptance.user_id == user.id,
                                                                   MgTermsAcceptance.terms_digest == digest))).first()
    if exists is None:
        db.add(MgTermsAcceptance(group_id=group.id, user_id=user.id, terms_version=group.terms_version, terms_digest=digest))
        await ledger.audit(db, group.id, "terms_accepted", user.id, {"digest": digest})
        await db.flush()


async def has_accepted(db: AsyncSession, group_id, user_id, digest: str) -> bool:
    return (await db.execute(select(MgTermsAcceptance.id).where(MgTermsAcceptance.group_id == group_id, MgTermsAcceptance.user_id == user_id,
                                                                 MgTermsAcceptance.terms_digest == digest))).first() is not None


# ── invitations ────────────────────────────────────────────────────────────────────────────────────
async def create_invite(db: AsyncSession, rules: Rules, actor_member: MgMember, group: MgGroup, *, phone: str | None = None,
                        max_uses: int = 1, as_link: bool = False) -> dict:
    if actor_member.role not in OFFICER_ROLES:
        raise GroupError("Only an officer can invite people", 403)
    if group.status in ("closing", "closed"):
        raise GroupError("This group is closed", 409)
    invitee = None
    if phone:
        invitee = (await db.execute(select(User).where(User.phone_number == phone.strip()))).scalar_one_or_none()
    # the same message whether or not that person has an account, so invitations cannot be used to find out who is registered
    token = secrets.token_urlsafe(24)
    row = MgInvite(group_id=group.id, token_hash=_hash(token), kind="link" if as_link or invitee is None else "user",
                   invitee_user_id=invitee.id if invitee else None, invitee_phone=phone.strip() if phone else None, created_by=actor_member.user_id,
                   expires_at=rules.now() + timedelta(hours=rules.get("invite_expiry_hours")),
                   max_uses=max(1, min(int(max_uses or 1), 200)) if as_link else 1)
    db.add(row)
    await ledger.audit(db, group.id, "invite_created", actor_member.user_id, {"kind": row.kind, "expires_at": row.expires_at.isoformat()})
    await db.flush()
    if invitee is not None:
        await tell(db, [invitee.id], "You are invited to a group", f"You have been invited to join {group.name}. Open the invitation to read its terms.", group_id=group.id)
    return {"token": token, "invite_id": str(row.id), "expires_at": row.expires_at.isoformat(), "kind": row.kind}


async def _invite(db: AsyncSession, rules: Rules, token: str) -> MgInvite:
    row = (await db.execute(select(MgInvite).where(MgInvite.token_hash == _hash(token or "")))).scalar_one_or_none()
    if row is None or row.revoked_at is not None or row.expires_at < rules.now() or row.uses >= row.max_uses:
        raise GroupError("This invitation is invalid or has expired", 410, "invite_invalid")
    return row


async def preview_invite(db: AsyncSession, rules: Rules, token: str) -> dict:
    inv = await _invite(db, rules, token)
    g = await get_group(db, inv.group_id)
    return {"group": {"id": str(g.id), "name": g.name, "purpose": g.purpose, "status": g.status}, **(await terms_for(db, rules, g))}


async def accept_invite(db: AsyncSession, rules: Rules, user, token: str, digest: str) -> MgMember:
    feature_open(rules)
    if not (getattr(user, "nin_linked", False) or getattr(user, "bvn_linked", False)) and not staff.is_staff_user(user):
        raise GroupError("Please complete your identity verification before joining a group", 403, "kyc_required")
    inv = await _invite(db, rules, token)
    if inv.invitee_user_id is not None and inv.invitee_user_id != user.id:
        raise GroupError("This invitation is invalid or has expired", 410, "invite_invalid")
    g = await get_group(db, inv.group_id, lock=True)
    if g.status in ("closing", "closed", "suspended"):
        raise GroupError("This group is not accepting members", 409, "group_closed")
    if g.group_type == "rotational" and not rules.get("rotation_enabled"):
        raise GroupError("Rotational groups are not open yet", 403, "rotation_off")
    existing = await get_member(db, g.id, user.id, active_only=False)
    if existing is not None and existing.status in ("active", "suspended"):
        raise GroupError("You are already in this group", 409, "already_member")
    if await active_member_count(db, g.id) >= member_cap(rules, g):
        raise GroupError("This group is full", 409, "group_full")
    await accept_terms(db, rules, user, g, digest)          # raises if the terms changed or were not shown
    if existing is not None:                                  # rejoining after leaving
        existing.status, existing.role, existing.left_at, existing.joined_at = "active", "member", None, rules.now()
        member = existing
    else:
        member = MgMember(group_id=g.id, user_id=user.id, role="member", status="active")
        db.add(member)
    inv.uses += 1
    await ledger.audit(db, g.id, "member_joined", user.id, {"via": inv.kind})
    await db.flush()
    officers = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == g.id, MgMember.role.in_(OFFICER_ROLES), MgMember.status == "active"))).scalars().all()
    await tell(db, officers, "New member joined", f"{user.full_name} joined {g.name}.", group_id=g.id)
    return member


async def revoke_invite(db: AsyncSession, actor_member: MgMember, invite_id) -> None:
    inv = await db.get(MgInvite, invite_id)
    if inv is None or inv.group_id != actor_member.group_id or actor_member.role not in OFFICER_ROLES:
        raise GroupError("Invitation not found", 404)
    inv.revoked_at = datetime.now(timezone.utc)
    await db.flush()


# ── members and roles ──────────────────────────────────────────────────────────────────────────────
async def set_role(db: AsyncSession, actor_member: MgMember, group: MgGroup, target_user_id, role: str) -> MgMember:
    if actor_member.role != "admin":
        raise GroupError("Only the admin can give roles", 403)
    if role not in ("officer", "member"):
        raise GroupError("Roles you can give: officer or member")
    target = await get_member(db, group.id, target_user_id)
    if target is None or target.role == "admin":
        raise GroupError("Member not found", 404)
    user = await db.get(User, target_user_id)
    if role == "officer" and staff.is_staff_user(user):
        raise GroupError("MonieKing staff cannot hold an officer role in a group", 403, "staff_no_role")
    if role == "member":
        pending = (await db.execute(text("SELECT 1 FROM mg_withdrawals WHERE group_id = :g AND status IN ('pending_group_approval','awaiting_monieking_approval','approved','claimed','processing') LIMIT 1"), {"g": group.id})).first()
        if pending:
            raise GroupError("Officers cannot be changed while a withdrawal is still being processed", 409, "withdrawal_open")
    target.role = role
    await ledger.audit(db, group.id, "role_changed", actor_member.user_id, {"user": str(target_user_id), "role": role})
    await db.flush()
    await tell(db, [target_user_id], "Your role changed", f"You are now {'an officer' if role == 'officer' else 'a member'} of {group.name}.", group_id=group.id)
    return target


async def set_member_status(db: AsyncSession, actor_member: MgMember, group: MgGroup, target_user_id, status: str, reason: str | None = None) -> MgMember:
    """Suspended members may still settle what they owe, but no new obligations are created while suspended."""
    if actor_member.role not in OFFICER_ROLES:
        raise GroupError("Only an officer can do this", 403)
    if status not in ("active", "suspended", "removed"):
        raise GroupError("Choose active, suspended or removed")
    target = await get_member(db, group.id, target_user_id)
    if target is None:
        raise GroupError("Member not found", 404)
    if target.role == "admin":
        raise GroupError("The admin cannot be suspended or removed", 409)
    if target.role == "officer" and actor_member.role != "admin":
        raise GroupError("Only the admin can suspend or remove an officer", 403)
    if status == "removed":
        raise GroupError("To remove a member, use the exit process so their money is calculated and paid back", 409, "use_exit")
    target.status = status
    await ledger.audit(db, group.id, f"member_{status}", actor_member.user_id, {"user": str(target_user_id), "reason": reason})
    await db.flush()
    await tell(db, [target_user_id], "Your membership changed", f"Your membership in {group.name} is now {status}.", group_id=group.id)
    return target


async def set_auto_pay(db: AsyncSession, rules: Rules, member: MgMember, on: bool) -> MgMember:
    if on and not rules.get("auto_pay_enabled"):
        raise GroupError("Automatic payment is not available yet", 403)
    member.auto_pay = bool(on)
    await db.flush()
    return member


# ── the contribution plan ──────────────────────────────────────────────────────────────────────────
def _plan_dict(p: MgPlan) -> dict:
    return {"id": str(p.id), "status": p.status, "amount_kobo": p.amount_kobo, "frequency": p.frequency, "start_date": p.start_date.isoformat(),
            "cycles_count": p.cycles_count, "end_date": p.end_date.isoformat(), "target_kobo": p.target_kobo, "grace_days": p.grace_days,
            "allow_partial": p.allow_partial, "allow_overpay": p.allow_overpay,
            "expected_per_member_kobo": p.amount_kobo * p.cycles_count}


async def plan_check(db: AsyncSession, rules: Rules, group: MgGroup, plan: MgPlan) -> list[dict]:
    return logic.plan_warnings(members_now=await active_member_count(db, group.id), member_limit=member_cap(rules, group), amount=plan.amount_kobo,
                               cycles=plan.cycles_count, target=plan.target_kobo, tolerance_pct=rules.get("target_tolerance_pct"),
                               max_balance=rules.get("max_group_balance_kobo"), min_amount=rules.get("min_contribution_kobo"))


async def save_plan(db: AsyncSession, rules: Rules, actor_member: MgMember, group: MgGroup, data: dict) -> dict:
    if actor_member.role != "admin":
        raise GroupError("Only the admin can set up the contribution plan", 403)
    if group.status != "draft":
        raise GroupError("The plan is locked once the group is active. Changes go through the approval process.", 409, "plan_locked")
    freq = data.get("frequency")
    if freq not in logic.FREQUENCIES:
        raise GroupError("Choose daily, weekly or monthly")
    try:
        start = date.fromisoformat(str(data.get("start_date")))
    except ValueError:
        raise GroupError("Enter the start date as YYYY-MM-DD")
    if start < today_utc():
        raise GroupError("The first due date cannot be in the past")
    amount, target = int(data.get("amount_kobo") or 0), int(data.get("target_kobo") or 0)
    if amount <= 0 or target <= 0:
        raise GroupError("Enter the contribution amount and the group target")
    if data.get("cycles_count"):
        cycles = int(data["cycles_count"])
    elif data.get("end_date"):
        cycles = logic.cycles_until(start, freq, date.fromisoformat(str(data["end_date"])))
    else:
        raise GroupError("Enter how many contribution cycles there will be, or the end date")
    if not 1 <= cycles <= 800:
        raise GroupError("The plan must have between 1 and 800 cycles")
    grace = int(data.get("grace_days") or 0)
    if not 0 <= grace <= rules.get("grace_days_max"):
        raise GroupError(f"The grace period can be at most {rules.get('grace_days_max')} days")
    end = logic.due_dates(start, freq, cycles)[-1]
    plan = await draft_plan(db, group.id)
    fields = dict(amount_kobo=amount, frequency=freq, start_date=start, cycles_count=cycles, end_date=end, target_kobo=target, grace_days=grace,
                  allow_partial=bool(data.get("allow_partial", False)), allow_overpay=bool(data.get("allow_overpay", True)))
    if plan is None:
        plan = MgPlan(group_id=group.id, created_by=actor_member.user_id, status="draft", **fields)
        db.add(plan)
    else:
        for k, v in fields.items():
            setattr(plan, k, v)
    group.terms_version += 1                      # anyone who accepted the old figures must accept the new ones
    await db.flush()
    await ledger.audit(db, group.id, "plan_saved", actor_member.user_id, _plan_dict(plan))
    return {"plan": _plan_dict(plan), "warnings": await plan_check(db, rules, group, plan)}


async def generate_cycles(db: AsyncSession, plan: MgPlan) -> None:
    for i, d in enumerate(logic.due_dates(plan.start_date, plan.frequency, plan.cycles_count), 1):
        db.add(MgCycle(plan_id=plan.id, group_id=plan.group_id, cycle_no=i, due_date=d, grace_end_date=d + timedelta(days=plan.grace_days), amount_kobo=plan.amount_kobo))
    await db.flush()


async def readiness(db: AsyncSession, rules: Rules, group: MgGroup) -> dict:
    """Everything that must be true before a group can go live, listed at once."""
    problems: list[str] = []
    plan = await draft_plan(db, group.id)
    if plan is None:
        problems.append("Set up the contribution plan (amount, target, frequency and timeframe).")
    if not (group.exit_policy_text or "").strip():
        problems.append("Write the exit, refund and outstanding-obligation terms members must accept.")
    people = (await db.execute(select(MgMember).where(MgMember.group_id == group.id, MgMember.status == "active"))).scalars().all()
    admins = [m for m in people if m.role == "admin"]
    officers = [m for m in people if m.role == "officer"]
    if len(admins) != 1 or len(officers) < rules.get("min_officers"):
        problems.append(f"A group needs an admin and at least {rules.get('min_officers')} other officers (three different people). It has {len(officers)}.")
    for m in admins + officers:
        u = await db.get(User, m.user_id)
        if staff.is_staff_user(u):
            problems.append(f"{u.full_name} is MonieKing staff and cannot hold a financial role in a group.")
    if plan is not None:
        cur = await terms_for(db, rules, group)
        missing = [m for m in people if not await has_accepted(db, group.id, m.user_id, cur["digest"])]
        if missing:
            names = [(await db.get(User, m.user_id)).full_name for m in missing][:10]
            problems.append(f"These members have not accepted the current terms yet: {', '.join(names)}.")
    warnings = await plan_check(db, rules, group, plan) if plan else []
    errors = [w for w in warnings if w["severity"] == "error"]
    problems += [w["message"] for w in errors]
    return {"ready": not problems, "problems": problems, "warnings": [w for w in warnings if w["severity"] == "warning"],
            "members": len(people), "officers": len(officers)}


async def activate_group(db: AsyncSession, rules: Rules, actor_member: MgMember, group: MgGroup, acknowledge_warnings: bool) -> MgGroup:
    if actor_member.role != "admin":
        raise GroupError("Only the admin can activate the group", 403)
    group = await get_group(db, group.id, lock=True)
    if group.status != "draft":
        raise GroupError("This group is already active or closed", 409)
    r = await readiness(db, rules, group)
    if r["problems"]:
        raise GroupError("The group is not ready to go live yet", 409, "not_ready", {"problems": r["problems"], "warnings": r["warnings"]})
    if r["warnings"] and not acknowledge_warnings:
        raise GroupError("Please read the warnings about the group's figures and confirm to continue", 409, "acknowledge_warnings", {"warnings": r["warnings"]})
    if rules.get("pilot_only"):
        n = int((await db.execute(select(func.count()).select_from(MgGroup).where(MgGroup.status == "active"))).scalar_one())
        if n >= rules.get("max_pilot_groups"):
            raise GroupError("The pilot already has the most active groups it allows", 409, "pilot_full")
    plan = await draft_plan(db, group.id)
    plan.status, plan.activated_at = "active", rules.now()
    group.status, group.activated_at = "active", rules.now()
    await db.flush()
    await generate_cycles(db, plan)
    await ensure_obligations(db, group, plan, today_utc())
    await ledger.audit(db, group.id, "group_activated", actor_member.user_id, {"warnings_acknowledged": bool(r["warnings"])})
    members = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == group.id, MgMember.status == "active"))).scalars().all()
    await tell(db, members, "Your group is now active", f"{group.name} is active. First contribution due {plan.start_date.isoformat()}.", group_id=group.id)
    return group


# ── cycles and obligations ─────────────────────────────────────────────────────────────────────────
async def ensure_obligations(db: AsyncSession, group: MgGroup, plan: MgPlan, today: date) -> int:
    """Every active member owes every cycle that has come due, plus the next one (so they can pay early). Suspended members owe nothing new."""
    cycles = (await db.execute(select(MgCycle).where(MgCycle.plan_id == plan.id).order_by(MgCycle.cycle_no))).scalars().all()
    wanted, seen_future = [], False
    for c in cycles:
        if c.due_date <= today:
            wanted.append(c)
        elif not seen_future:
            wanted.append(c)
            seen_future = True
    if not wanted:
        return 0
    members = (await db.execute(select(MgMember).where(MgMember.group_id == group.id, MgMember.status == "active"))).scalars().all()
    have = {(cid, mid) for cid, mid in (await db.execute(select(MgObligation.cycle_id, MgObligation.member_id).where(MgObligation.group_id == group.id))).all()}
    made = 0
    for c in wanted:
        for m in members:
            if (c.id, m.id) in have or m.joined_at.date() > c.due_date and c.due_date <= today:
                continue
            paid = 0
            if m.credit_kobo > 0:                                         # extra money carried from an earlier overpayment
                paid = min(m.credit_kobo, c.amount_kobo) if plan.allow_partial else (c.amount_kobo if m.credit_kobo >= c.amount_kobo else 0)
                m.credit_kobo -= paid
            db.add(MgObligation(cycle_id=c.id, group_id=group.id, member_id=m.id, user_id=m.user_id, due_kobo=c.amount_kobo, paid_kobo=paid,
                                status=logic.obligation_status(c.amount_kobo, paid, today, c.grace_end_date)))
            made += 1
    await db.flush()
    return made


async def refresh_statuses(db: AsyncSession, group_id, today: date) -> None:
    await db.execute(text("""
        UPDATE mg_obligations o SET status = CASE WHEN o.paid_kobo >= o.due_kobo THEN 'paid'
                                                  WHEN c.grace_end_date < :today THEN 'overdue'
                                                  WHEN o.paid_kobo > 0 THEN 'partial' ELSE 'pending' END
          FROM mg_cycles c
         WHERE c.id = o.cycle_id AND o.group_id = :g
           AND o.status <> CASE WHEN o.paid_kobo >= o.due_kobo THEN 'paid' WHEN c.grace_end_date < :today THEN 'overdue'
                                WHEN o.paid_kobo > 0 THEN 'partial' ELSE 'pending' END"""), {"g": group_id, "today": today})


# ── changing the plan once it has started: group approval, next cycle only ─────────────────────────
async def propose_plan_change(db: AsyncSession, rules: Rules, actor_member: MgMember, group: MgGroup, changes: dict, reason: str) -> MgPlanChange:
    if actor_member.role not in OFFICER_ROLES:
        raise GroupError("Only an officer can propose a change", 403)
    plan = await active_plan(db, group.id)
    if plan is None:
        raise GroupError("There is no active plan to change", 409)
    if not (reason or "").strip():
        raise GroupError("Say why the change is needed")
    bad = [k for k in changes if k not in CHANGEABLE]
    if bad or not changes:
        raise GroupError("Only the amount, target, grace period and part/extra payment rules can be changed. A new frequency or timeframe needs a new plan, which MonieKing support can set up with the group's approval.", 400, "not_changeable")
    if "amount_kobo" in changes and int(changes["amount_kobo"]) < rules.get("min_contribution_kobo"):
        raise GroupError("That amount is below the platform minimum")
    if "grace_days" in changes and not 0 <= int(changes["grace_days"]) <= rules.get("grace_days_max"):
        raise GroupError(f"The grace period can be at most {rules.get('grace_days_max')} days")
    if (await db.execute(select(MgPlanChange.id).where(MgPlanChange.plan_id == plan.id, MgPlanChange.status == "pending"))).first():
        raise GroupError("Another change is already waiting for approval", 409, "change_pending")
    cycles = (await db.execute(select(MgCycle).where(MgCycle.plan_id == plan.id, MgCycle.due_date > today_utc()).order_by(MgCycle.cycle_no))).scalars().all()
    if not cycles:
        raise GroupError("The plan has no cycles left to change", 409)
    ch = MgPlanChange(group_id=group.id, plan_id=plan.id, proposed_by=actor_member.user_id, proposal={k: (v if isinstance(v, bool) else int(v)) for k, v in changes.items()},
                      effective_cycle_no=cycles[0].cycle_no, reason=reason.strip())
    db.add(ch)
    await ledger.audit(db, group.id, "plan_change_proposed", actor_member.user_id, {"proposal": ch.proposal, "effective_cycle_no": ch.effective_cycle_no})
    await db.flush()
    others = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == group.id, MgMember.role.in_(OFFICER_ROLES), MgMember.status == "active"))).scalars().all()
    await tell(db, [u for u in others if u != actor_member.user_id], "A plan change needs your approval", f"A change to {group.name}'s plan was proposed.", group_id=group.id)
    return ch


async def decide_plan_change(db: AsyncSession, rules: Rules, actor_member: MgMember, group: MgGroup, change_id, approve: bool) -> MgPlanChange:
    if actor_member.role not in OFFICER_ROLES:
        raise GroupError("Only an officer can decide a change", 403)
    ch = await db.get(MgPlanChange, change_id)
    if ch is None or ch.group_id != group.id or ch.status != "pending":
        raise GroupError("That change is not waiting for a decision", 404)
    if ch.proposed_by == actor_member.user_id:
        raise GroupError("You cannot approve your own proposal", 403, "own_request")
    if await db.get(MgPlanChangeApproval, (change_id, actor_member.user_id)) is not None:
        raise GroupError("You have already decided this", 409)
    db.add(MgPlanChangeApproval(change_id=change_id, approver_id=actor_member.user_id, decision="approve" if approve else "reject"))
    await db.flush()
    if not approve:
        ch.status, ch.decided_at = "rejected", rules.now()
        await ledger.audit(db, group.id, "plan_change_rejected", actor_member.user_id, {"change": str(change_id)})
        return ch
    n = int((await db.execute(select(func.count()).select_from(MgPlanChangeApproval).where(MgPlanChangeApproval.change_id == change_id, MgPlanChangeApproval.decision == "approve"))).scalar_one())
    if n >= rules.get("plan_change_approvals"):
        await _apply_plan_change(db, rules, group, ch)
    return ch


async def _apply_plan_change(db: AsyncSession, rules: Rules, group: MgGroup, ch: MgPlanChange) -> None:
    plan = await db.get(MgPlan, ch.plan_id)
    p = ch.proposal
    for k in ("target_kobo", "grace_days", "allow_partial", "allow_overpay"):
        if k in p:
            setattr(plan, k, p[k])
    if "amount_kobo" in p or "grace_days" in p:
        cycles = (await db.execute(select(MgCycle).where(MgCycle.plan_id == plan.id, MgCycle.cycle_no >= ch.effective_cycle_no))).scalars().all()
        for c in cycles:
            if "amount_kobo" in p:
                c.amount_kobo = p["amount_kobo"]
            if "grace_days" in p:
                c.grace_end_date = c.due_date + timedelta(days=p["grace_days"])
        if "amount_kobo" in p:
            plan.amount_kobo = p["amount_kobo"]
            ids = [c.id for c in cycles]
            # an obligation already part-paid keeps the old amount; the change then starts from the cycle after it
            await db.execute(update(MgObligation).where(MgObligation.cycle_id.in_(ids), MgObligation.paid_kobo == 0).values(due_kobo=p["amount_kobo"]))
    plan_cycles = plan.cycles_count
    ch.status, ch.decided_at = "applied", rules.now()
    group.terms_version += 1
    await ledger.audit(db, group.id, "plan_change_applied", None, {"change": str(ch.id), "proposal": p, "from_cycle": ch.effective_cycle_no, "cycles": plan_cycles})
    members = (await db.execute(select(MgMember.user_id).where(MgMember.group_id == group.id, MgMember.status.in_(("active", "suspended"))))).scalars().all()
    await tell(db, members, "The group's plan changed", f"{group.name}: the approved change takes effect from cycle {ch.effective_cycle_no}. Open the group to read it.", group_id=group.id)
    await db.flush()


# ── what people see ────────────────────────────────────────────────────────────────────────────────
def _can_see_amounts(group: MgGroup, viewer: MgMember | None) -> bool:
    return viewer is not None and (viewer.role in OFFICER_ROLES or group.amount_visibility == "members")


async def dashboard(db: AsyncSession, rules: Rules, group: MgGroup, viewer: MgMember | None) -> dict:
    today = today_utc()
    plan = await active_plan(db, group.id) or await draft_plan(db, group.id)
    if plan is not None and plan.status == "active":
        await ensure_obligations(db, group, plan, today)
        await refresh_statuses(db, group.id, today)
    bal, res = await ledger.balance(db, group.id), await ledger.reserved(db, group.id)
    collected = int((await db.execute(text("SELECT COALESCE(SUM(delta_kobo),0) FROM mg_journal WHERE group_id=:g AND entry_type IN ('contribution','contribution_reversal')"), {"g": group.id})).scalar_one())
    out = {"group": {"id": str(group.id), "group_no": group.group_no, "name": group.name, "description": group.description, "purpose": group.purpose,
                     "category": group.category, "group_type": group.group_type, "status": group.status, "tier": group.tier, "is_test": group.is_test,
                     "member_limit": group.member_limit, "exit_charge_bps": group.exit_charge_bps, "amount_visibility": group.amount_visibility},
           "my_role": viewer.role if viewer else None, "my_auto_pay": bool(viewer.auto_pay) if viewer is not None else None, "balance_kobo": bal, "reserved_kobo": res, "available_kobo": bal - res,
           "contributions_collected_kobo": collected, "members_total": await active_member_count(db, group.id), "plan": None}
    if plan is not None:
        cycles = (await db.execute(select(MgCycle).where(MgCycle.plan_id == plan.id).order_by(MgCycle.cycle_no))).scalars().all()
        cur = [c for c in cycles if c.due_date <= today]
        cur_cycle = cur[-1] if cur else (cycles[0] if cycles else None)
        nxt = next((c for c in cycles if c.due_date > today), None)
        out["plan"] = {**_plan_dict(plan), "target_progress_pct": round(100 * collected / plan.target_kobo, 1) if plan.target_kobo else 0,
                       "outstanding_to_target_kobo": max(plan.target_kobo - collected, 0), "current_cycle_no": cur_cycle.cycle_no if cur_cycle else None,
                       "next_due_date": nxt.due_date.isoformat() if nxt else None, "cycles_done": len(cur)}
        if cur_cycle is not None and plan.status == "active":
            rows = (await db.execute(select(MgObligation.status, func.count(), func.coalesce(func.sum(MgObligation.due_kobo - MgObligation.paid_kobo), 0))
                                     .where(MgObligation.cycle_id == cur_cycle.id).group_by(MgObligation.status))).all()
            by = {s: (int(n), int(k)) for s, n, k in rows}
            out["current_cycle"] = {"cycle_no": cur_cycle.cycle_no, "due_date": cur_cycle.due_date.isoformat(),
                                    "paid": by.get("paid", (0, 0))[0], "yet_to_pay": sum(n for s, (n, _) in by.items() if s != "paid"),
                                    "overdue": by.get("overdue", (0, 0))[0]}
            if _can_see_amounts(group, viewer):
                out["current_cycle"]["outstanding_kobo"] = sum(k for s, (_, k) in by.items() if s != "paid")
            ov = (await db.execute(select(func.count(), func.coalesce(func.sum(MgObligation.due_kobo - MgObligation.paid_kobo), 0)).where(MgObligation.group_id == group.id, MgObligation.status == "overdue"))).one()
            out["overdue"] = {"count": int(ov[0]), **({"amount_kobo": int(ov[1])} if _can_see_amounts(group, viewer) else {})}
    return out


async def member_list(db: AsyncSession, group: MgGroup, viewer: MgMember | None) -> list[dict]:
    """Everyone sees who has paid and who has not. Amounts follow the group's privacy setting."""
    today = today_utc()
    plan = await active_plan(db, group.id)
    cyc = None
    if plan is not None:
        cs = (await db.execute(select(MgCycle).where(MgCycle.plan_id == plan.id, MgCycle.due_date <= today).order_by(MgCycle.cycle_no.desc()).limit(1))).scalar_one_or_none()
        cyc = cs
    rows = (await db.execute(select(MgMember, User.full_name).join(User, User.id == MgMember.user_id).where(MgMember.group_id == group.id, MgMember.status.in_(("active", "suspended"))).order_by(MgMember.joined_at))).all()
    ob = {}
    if cyc is not None:
        ob = {o.member_id: o for o in (await db.execute(select(MgObligation).where(MgObligation.cycle_id == cyc.id))).scalars().all()}
    show = _can_see_amounts(group, viewer)
    out = []
    for m, name in rows:
        o = ob.get(m.id)
        item = {"user_id": str(m.user_id), "name": name, "role": m.role, "status": m.status,
                "payment_status": None if o is None else ("paid" if o.status == "paid" else "overdue" if o.status == "overdue" else "not_paid")}
        if show or (viewer is not None and viewer.user_id == m.user_id):
            item["contributed_kobo"] = await ledger.member_contributed(db, group.id, m.user_id)
            if o is not None:
                item["outstanding_kobo"] = o.due_kobo - o.paid_kobo
        out.append(item)
    return out

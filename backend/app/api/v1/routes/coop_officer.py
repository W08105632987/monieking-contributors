"""Officer tools for the customers she manages in the cooperative: find them, fill in their details after registration,
and verify their NIN for them. Joining, paying in, withdrawing, loans and the text-alert switch are the ordinary
/coop endpoints with the header `X-Acting-As: <customer id>` (see app/coop/acting.py)."""
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.coop import acting, bank, ledger, service, settings_store
from app.coop.errors import CoopError
from app.coop.models import CoopMember, CoopMemberBank
from app.core.database import get_db
from app.core.dependencies import OfficerOnly, invalidate_user_cache
from app.core.limiter import limiter
from app.models.notification import NotificationType
from app.models.user import User, UserRole
from app.services.notification_service import send_notification
from app.utils.audit import log_action

logger = logging.getLogger("monieking.coop.officer")
router = APIRouter(prefix="/coop/officer", tags=["coop-officer"])


async def _open(db: AsyncSession):
    rules = await settings_store.load_rules(db)
    if not rules.get("coop_enabled"):
        raise CoopError("The cooperative is not open yet", 403, "no_access")
    return rules


def _display(u: User) -> str:
    """What the officer sees: the name she registered the person under, even after the NIN name replaced it for the customer."""
    return u.registered_name or u.full_name


def _row(u: User, m: CoopMember | None, balance: int) -> dict:
    return {
        "id": str(u.id), "name": _display(u), "phone": u.phone_number,
        "nin_verified": bool(u.nin_linked), "locked": u.officer_edit_locked_at is not None,
        "is_member": bool(m and m.status == "active"), "member_status": m.status if m else None,
        "restricted": bool(m and service.is_restricted(m, u)), "balance_kobo": balance,
        "self_login_count": int(u.self_login_count or 0),
    }


def _eligible(officer: User):
    """Customers of the officer's zone she can run the cooperative for: she registered them, or she was added to help them."""
    return and_(User.role == UserRole.CUSTOMER, User.deleted_at.is_(None), User.zone_id == officer.zone_id,
                or_(User.is_manual_customer.is_(True), User.coop_officer_id == officer.id))


def _not_listed(officer: User):
    return and_(User.role == UserRole.CUSTOMER, User.deleted_at.is_(None), User.zone_id == officer.zone_id,
                User.is_manual_customer.is_(False), or_(User.coop_officer_id.is_(None), User.coop_officer_id != officer.id))


def _like(q: Optional[str]):
    term = f"%{(q or '').strip()}%"
    return or_(User.full_name.ilike(term), User.registered_name.ilike(term), User.phone_number.ilike(term))


@router.get("/customers")
async def customers(officer: OfficerOnly, q: Optional[str] = Query(None, max_length=60), limit: int = Query(40, ge=1, le=100),
                    offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db)):
    """The customers in the officer's zone she can run the cooperative for, with where each one stands. `not_listed_total` counts the
    zone customers who are not in this list (they signed up on their own); the app shows them in their own section."""
    await _open(db)
    if not officer.zone_id:
        return {"items": [], "total": 0, "not_listed_total": 0, "zone_total": 0}
    cond = _eligible(officer)
    if q and q.strip():
        cond = and_(cond, _like(q))
    total = (await db.execute(select(func.count()).select_from(User).where(cond))).scalar_one()
    not_listed = (await db.execute(select(func.count()).select_from(User).where(_not_listed(officer)))).scalar_one()
    users = (await db.execute(select(User).where(cond).order_by(func.lower(func.coalesce(User.registered_name, User.full_name))).limit(limit).offset(offset))).scalars().all()
    ids = [u.id for u in users]
    members = {m.user_id: m for m in (await db.execute(select(CoopMember).where(CoopMember.user_id.in_(ids)))).scalars().all()} if ids else {}
    bal: dict = {}
    if members:
        from app.coop.models import CoopJournal
        rows = (await db.execute(select(CoopJournal.member_id, func.coalesce(func.sum(CoopJournal.delta_kobo), 0))
                                 .where(CoopJournal.ledger == "contribution", CoopJournal.member_id.in_([m.id for m in members.values()]))
                                 .group_by(CoopJournal.member_id))).all()
        bal = {mid: int(v) for mid, v in rows}
    return {"total": total, "not_listed_total": not_listed, "zone_total": total + not_listed,
            "items": [{**_row(u, members.get(u.id), bal.get(members[u.id].id, 0) if u.id in members else 0), "own_account": not u.is_manual_customer} for u in users]}


_WHY = {
    "own_account": "Signed up on their own, so they have their own login. You can add them to your list if they are with you.",
    "other_officer": "Another officer already looks after their cooperative. Ask a director to move them.",
}


@router.get("/others")
async def not_listed(officer: OfficerOnly, q: Optional[str] = Query(None, max_length=60), limit: int = Query(40, ge=1, le=100),
                     offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db)):
    """Zone customers who are NOT in the officer's cooperative list, each with the reason, and whether she can add them."""
    await _open(db)
    if not officer.zone_id:
        return {"items": [], "total": 0}
    cond = _not_listed(officer)
    if q and q.strip():
        cond = and_(cond, _like(q))
    total = (await db.execute(select(func.count()).select_from(User).where(cond))).scalar_one()
    users = (await db.execute(select(User).where(cond).order_by(func.lower(User.full_name)).limit(limit).offset(offset))).scalars().all()
    ids = [u.id for u in users]
    members = {m.user_id: m for m in (await db.execute(select(CoopMember).where(CoopMember.user_id.in_(ids)))).scalars().all()} if ids else {}
    items = []
    for u in users:
        reason = "other_officer" if u.coop_officer_id else "own_account"
        m = members.get(u.id)
        items.append({"id": str(u.id), "name": u.full_name, "phone": u.phone_number, "reason": reason, "reason_text": _WHY[reason],
                      "can_add": reason == "own_account", "is_member": bool(m and m.status == "active"), "nin_verified": bool(u.nin_linked)})
    return {"total": total, "items": items}


class TakeOnBody(BaseModel):
    customer_present: bool = False


@router.post("/customers/{customer_id}/take-on")
@limiter.limit("30/minute")
async def take_on(request: Request, customer_id: str, body: TakeOnBody, officer: OfficerOnly, db: AsyncSession = Depends(get_db)):
    """Add a customer who signed up on their own to the officer's cooperative list. The customer stays in full control of their own
    account: the officer can join them, pay in and withdraw for them, never take loans or guarantees or change their details."""
    await _open(db)
    try:
        cid = uuid.UUID(customer_id)
    except ValueError:
        raise CoopError("Customer not found", 404)
    u = await db.get(User, cid)
    if u is None or u.role != UserRole.CUSTOMER or u.deleted_at is not None or not officer.zone_id or u.zone_id != officer.zone_id:
        raise CoopError("Customer not found in your zone", 404)
    if u.is_manual_customer or u.coop_officer_id == officer.id:
        return {"ok": True}                                         # already in her list
    if u.coop_officer_id is not None:
        raise CoopError("Another officer already looks after this customer's cooperative. Ask a director to move them.", 409, "other_officer")
    if not body.customer_present:
        raise CoopError("Confirm that the customer is with you and agrees to this.", 400, "customer_not_present")
    u.coop_officer_id, u.coop_officer_linked_at = officer.id, datetime.now(timezone.utc)
    await log_action(db, actor_id=officer.id, action="coop.officer_added_customer", entity_type="user", entity_id=str(u.id),
                     new_value={"officer": str(officer.id), "customer_present": True})
    await send_notification(db, user_id=u.id, title="Your officer can help with your cooperative",
                            body=f"{officer.full_name} was added to help with your cooperative: joining, paying in and withdrawing. You stay in full control of your account.",
                            type=NotificationType.INFO)
    await db.flush()
    return {"ok": True}


@router.delete("/customers/{customer_id}/take-on")
async def release(customer_id: str, officer: OfficerOnly, db: AsyncSession = Depends(get_db)):
    """Take a customer off the officer's list again (only the ones she added, never the ones she registered)."""
    await _open(db)
    try:
        u = await db.get(User, uuid.UUID(customer_id))
    except ValueError:
        u = None
    if u is None or u.coop_officer_id != officer.id:
        raise CoopError("Customer not found", 404)
    u.coop_officer_id, u.coop_officer_linked_at = None, None
    await log_action(db, actor_id=officer.id, action="coop.officer_released_customer", entity_type="user", entity_id=str(u.id), new_value={"officer": str(officer.id)})
    await db.flush()
    return {"ok": True}


@router.get("/customers/{customer_id}")
async def customer(customer_id: str, officer: OfficerOnly, db: AsyncSession = Depends(get_db)):
    """One customer as the officer needs to see them: details, what is missing, NIN state, and whether she can still edit."""
    rules = await _open(db)
    u = await acting.managed_customer(db, officer, customer_id)
    m = await service.member_of(db, u)
    b = await db.get(CoopMemberBank, m.id) if m else None
    return {
        **_row(u, m, await ledger.balance(db, m.id, "contribution") if m else 0),
        "verified_name": u.full_name if u.nin_linked else None,
        "email": u.email, "state_of_residence": u.state_of_residence,
        "next_of_kin_name": u.next_of_kin_name, "next_of_kin_phone": u.next_of_kin_phone,
        "bank": ({"bank_name": u.bank_name, "bank_code": u.bank_code, "account_number": u.account_number, "account_name": u.account_name}
                 if u.account_number else None),
        "coop_bank": bank.as_dict(b),
        "own_account": acting.has_own_account(u), "loans_allowed": not acting.has_own_account(u),
        "can_edit": u.officer_edit_locked_at is None and not acting.has_own_account(u),
        "logins_left": max(acting.SELF_LOGINS_TO_LOCK - int(u.self_login_count or 0), 0),
        "rules": {"registration_min_kobo": int(rules.get("registration_min_kobo")), "membership_fee_kobo": int(rules.get("membership_fee_kobo")),
                  "membership_fee_timing": rules.get("membership_fee_timing"), "nin_required": bool(rules.get("nin_required"))},
    }


# ── details the officer could not fill in at registration ───────────────────
class DetailsBody(BaseModel):
    bank_code: Optional[str] = Field(None, max_length=20)
    bank_name: Optional[str] = Field(None, max_length=120)
    account_number: Optional[str] = Field(None, max_length=20)
    next_of_kin_name: Optional[str] = Field(None, max_length=200)
    next_of_kin_phone: Optional[str] = Field(None, max_length=20)
    state_of_residence: Optional[str] = Field(None, max_length=60)
    pin: str


def _phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("234") and len(digits) == 13:
        digits = "0" + digits[3:]
    if not re.fullmatch(r"0\d{10}", digits):
        raise HTTPException(status_code=422, detail="Next of kin phone must be an 11-digit Nigerian number")
    return digits


@router.patch("/customers/{customer_id}/details")
@limiter.limit("20/minute")
async def edit_details(request: Request, customer_id: str, body: DetailsBody, officer: OfficerOnly, db: AsyncSession = Depends(get_db)):
    """Add or fix bank account, next of kin and state after registration. Allowed until the customer has signed in on their own 5 times;
    after that the details are theirs. The customer sees everything on their first sign-in and can change it."""
    await _open(db)
    u = await acting.managed_customer(db, officer, customer_id)
    if acting.has_own_account(u):
        raise CoopError("This customer has their own app account, so they change their details in their own app.", 403, "customer_own_account")
    if acting.is_locked(u):
        raise CoopError("This customer now signs in on their own, so their details are theirs to change.", 403, "customer_took_over")
    from app.services.pin_service import check_pin
    await check_pin(db, officer, body.pin, need_kyc=False)
    changed: dict = {}
    if body.account_number or body.bank_code:
        if not (body.account_number and body.bank_code):
            raise HTTPException(status_code=422, detail="Choose the bank and enter the 10-digit account number.")
        acct = re.sub(r"\D", "", body.account_number)
        if len(acct) != 10:
            raise HTTPException(status_code=422, detail="An account number has 10 digits")
        from app.integrations.monnify import get_payment_provider
        try:
            name = await get_payment_provider().resolve_account_name(acct, body.bank_code)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception:
            raise HTTPException(status_code=502, detail="Could not verify this account right now. Please try again.")
        u.bank_code, u.bank_name, u.account_number, u.account_name = body.bank_code, (body.bank_name or body.bank_code), acct, name
        changed["bank"] = {"bank": body.bank_code, "account_last4": acct[-4:], "account_name": name}
    if body.next_of_kin_name is not None:
        n = " ".join(body.next_of_kin_name.split())
        if n and len(n) < 2:
            raise HTTPException(status_code=422, detail="Enter the next of kin's full name")
        u.next_of_kin_name = n or None
        changed["next_of_kin_name"] = True
    if body.next_of_kin_phone is not None:
        u.next_of_kin_phone = _phone(body.next_of_kin_phone) if body.next_of_kin_phone.strip() else None
        changed["next_of_kin_phone"] = True
    if body.state_of_residence is not None:
        u.state_of_residence = body.state_of_residence.strip() or None
        changed["state_of_residence"] = True
    if not changed:
        raise HTTPException(status_code=400, detail="Nothing to change")
    await log_action(db, actor_id=officer.id, action="user.details_added_by_officer", entity_type="user", entity_id=str(u.id), new_value=changed)
    if "bank" in changed:
        await send_notification(db, user_id=u.id, title="Bank account added",
                                body=f"Your officer added your bank account ({u.bank_name}, ending {changed['bank']['account_last4']}). If this is not right, change it in your profile.",
                                type=NotificationType.INFO)
    await db.flush()
    await invalidate_user_cache(str(u.id))
    return await customer(customer_id, officer, db)


# ── NIN verification for the customer ───────────────────────────────────────
class NinBody(BaseModel):
    nin: str


class NinConfirmBody(NinBody):
    proof: str
    customer_present: bool = False
    accept_name: bool = False      # the NIN name differs from the registered name and the officer confirms it is the same person
    pin: str


@router.post("/customers/{customer_id}/nin/preview")
@limiter.limit("6/minute")
async def nin_preview(request: Request, customer_id: str, body: NinBody, officer: OfficerOnly, db: AsyncSession = Depends(get_db)):
    """Look the NIN up and show the name on it next to the name the customer was registered under. A difference is not an error:
    the officer is asked to confirm it, and the NIN name becomes the customer's name."""
    from app.api.v1.routes.kyc import lookup_nin_name
    from app.services import kyc_flow
    from app.verification.normalize import mask_id
    await _open(db)
    u = await acting.managed_customer(db, officer, customer_id)
    if acting.has_own_account(u):
        raise CoopError("This customer has their own app account, so they verify their NIN in their own app.", 403, "customer_own_account")
    if u.nin_linked or u.bvn_linked:
        raise HTTPException(status_code=409, detail="This customer is already verified.")
    if acting.is_locked(u):
        raise CoopError("This customer now signs in on their own and can verify their NIN themselves.", 403, "customer_took_over")
    uid, registered = u.id, _display(u)
    fields, verified_name = await lookup_nin_name(db, body.nin, user_id=uid, source="officer")
    ok = kyc_flow.names_match(registered, verified_name)
    proof = kyc_flow.make_proof(user_id=str(uid), kind="nin", number=fields["nin"], name=verified_name, name_ok=ok)
    return {"verified_name": verified_name, "registered_name": registered, "name_matches": ok, "id_masked": mask_id(fields["nin"]), "proof": proof}


@router.post("/customers/{customer_id}/nin/confirm")
@limiter.limit("6/minute")
async def nin_confirm(request: Request, customer_id: str, body: NinConfirmBody, officer: OfficerOnly, db: AsyncSession = Depends(get_db)):
    """Finish the customer's KYC. Needs: the customer is with the officer, the officer's PIN, and (if the names differ) her confirmation.
    The virtual account is created straight away, in the NIN name, even though the customer has no phone yet."""
    from app.api.v1.routes.kyc import finish_nin_kyc
    from app.services import kyc_flow
    from app.services.pin_service import check_pin
    from app.verification.normalize import InputError, normalize_inputs
    await _open(db)
    u = await acting.managed_customer(db, officer, customer_id)
    if acting.has_own_account(u):
        raise CoopError("This customer has their own app account, so they verify their NIN in their own app.", 403, "customer_own_account")
    if u.nin_linked or u.bvn_linked:
        raise HTTPException(status_code=409, detail="This customer is already verified.")
    if acting.is_locked(u):
        raise CoopError("This customer now signs in on their own and can verify their NIN themselves.", 403, "customer_took_over")
    if not body.customer_present:
        raise HTTPException(status_code=400, detail="Confirm that the customer is with you before verifying their NIN.")
    try:
        number = normalize_inputs("nin", {"nin": body.nin})["nin"]
    except InputError as e:
        raise HTTPException(status_code=422, detail=str(e))
    proof = kyc_flow.read_proof(body.proof, user_id=str(u.id), kind="nin", number=number)
    if not proof.get("ok") and not body.accept_name:
        raise HTTPException(status_code=422, detail={"code": "name_mismatch", "message": "The name on the NIN is different from the name this customer was registered under. Confirm it is the same person to continue."})
    await check_pin(db, officer, body.pin, need_kyc=False)

    verified = proof["n"]
    registered = _display(u)
    differs = (verified or "").strip().casefold() != (registered or "").strip().casefold()
    if differs:
        # The NIN name is the customer's name from now on (their account, the cooperative, everywhere they look). The officer keeps the old one.
        u.registered_name = registered
        u.full_name = verified
        await db.flush()
    cb = None
    if (m := await service.member_of(db, u)) is not None:
        cb = await db.get(CoopMemberBank, m.id)
        if cb is not None:     # the payout account name is compared with the name on the account, which just changed
            cb.name_match = bank.names_match(cb.account_name, u.full_name)
            cb.name_note = None if cb.name_match else "The account name does not match your MonieKing name"
    await log_action(db, actor_id=officer.id, action="kyc.officer_confirmed_identity", entity_type="user", entity_id=str(u.id),
                     new_value={"customer_present": True, "name_mismatch_confirmed": bool(differs), "registered_name": registered, "verified_name": verified})
    await finish_nin_kyc(db, u.id, number, verified, actor_id=officer.id, assisted=True, by="officer")
    await send_notification(db, user_id=u.id, title="Your identity is verified",
                            body=f"Your officer verified your NIN. Your name on MonieKing is {verified}." if differs else "Your officer verified your NIN.",
                            type=NotificationType.INFO)
    return {"message": "Verified", "verified_name": verified, "name_changed": bool(differs), "registered_name": registered}

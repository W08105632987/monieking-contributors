"""Director powers over a single customer: reset password, fund wallet manually, delete with a clear warning.
Every action needs the director's PIN and is written to the audit log."""
import secrets
import string
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import DirectorOnly
from app.models.card import ContributionCard, CardStatus
from app.models.notification import NotificationType
from app.models.user import User, UserRole, UserStatus
from app.models.wallet import TxCategory
from app.models.withdrawal import Withdrawal, WithdrawalStatus
from app.services import purge_service
from app.services.notification_service import send_notification
from app.services.user_service import resolve_user
from app.services.wallet_service import credit_wallet, debit_wallet, get_or_create_wallet
from app.services.pin_service import check_pin
from app.utils.audit import log_action
from app.services.fund_guard import funding_authority

router = APIRouter(prefix="/customer-admin", tags=["customer-admin"])


async def _customer(db: AsyncSession, user_id: str) -> User:
    user = await resolve_user(db, user_id)
    if not user or user.role != UserRole.CUSTOMER:
        raise HTTPException(status_code=404, detail="Customer not found")
    return user


async def _person(db: AsyncSession, user_id: str) -> User:
    """A customer OR an officer: the people a director may reset passwords, PINs and withdrawal passwords for."""
    user = await resolve_user(db, user_id)
    if not user or user.role not in (UserRole.CUSTOMER, UserRole.OFFICER):
        raise HTTPException(status_code=404, detail="Person not found")
    return user


def _temp_password(n: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(n))
        if any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw):
            return pw


class PinBody(BaseModel):
    pin: str


@router.post("/{user_id}/reset-password")
async def reset_password(user_id: str, body: PinBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Sets a new temporary password and hands it to the DIRECTOR, who then chooses how to pass it on:
    copy it, WhatsApp, SMS or email (see /send-password). Nothing is sent to the customer automatically.
    The password is never written to the audit log."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    from app.services.default_password import new_temporary_password
    from app.core.security import hash_password
    from app.core.dependencies import invalidate_user_cache
    pw = new_temporary_password()   # random; they are asked to change it at every login until they do
    from app.utils.supabase_admin_client import supabase_admin_request
    await supabase_admin_request(
        "PUT", f"/auth/v1/admin/users/{user.id}", json={"password": pw},
        failure_detail="Couldn't reach the login service to reset this password. Please try again.",
    )
    user.login_password_hash = hash_password(pw)
    user.must_change_password = True
    user.login_failed_attempts = 0       # a reset also lifts a login lockout
    user.login_locked_until = None
    await log_action(db, actor_id=director.id, action="user.password_reset", entity_type="user", entity_id=str(user.id),
                     new_value={"role": user.role.value})
    await db.flush()
    await invalidate_user_cache(str(user.id))
    return {"message": "Password reset", "temporary_password": pw, "phone_number": user.phone_number, "role": user.role.value,
            "email": user.email if (user.email and user.email_verified_at) else None, "sms_sent": False}


class SendPasswordBody(BaseModel):
    channel: str = Field(pattern="^(sms|email)$")
    temporary_password: str = Field(pattern="^[A-Za-z0-9]{8,32}$")   # the default (phone + MK) fits this
    pin: str


@router.post("/{user_id}/send-password")
async def send_password(user_id: str, body: SendPasswordBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Send the temporary password the director just generated, by SMS or to the customer's verified email."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    text_msg = f"MonieKing: your password was reset by a director. Temporary password: {body.temporary_password}. Please log in and change it now."
    if body.channel == "sms":
        from app.services.sms_service import send_sms
        try:
            ok = await send_sms(user.phone_number, text_msg)
        except Exception:
            ok = False
        if ok is False:
            raise HTTPException(status_code=502, detail="The SMS could not be delivered. Copy the password or use WhatsApp instead.")
    else:
        if not (user.email and user.email_verified_at):
            raise HTTPException(status_code=400, detail="This customer has no verified email address. Use SMS or WhatsApp instead.")
        from app.integrations.email_sender import send_email
        ok = await send_email(to=[user.email], subject="Your MonieKing password was reset",
                              body=text_msg + "\n\nIf you did not expect this, contact MonieKing support.")
        if not ok:
            raise HTTPException(status_code=502, detail="The email could not be sent. Copy the password or use WhatsApp instead.")
    await log_action(db, actor_id=director.id, action="user.password_sent", entity_type="user", entity_id=str(user.id), new_value={"channel": body.channel})
    return {"sent": True, "channel": body.channel}


class ResetKind(BaseModel):
    pin: str


@router.post("/{user_id}/reset-payment-pin")
async def reset_payment_pin(user_id: str, body: ResetKind, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Clears the person's payment PIN (and any PIN lockout). They set a new one themselves the next time they open the app."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    from app.core.dependencies import invalidate_user_cache
    user.payment_pin_hash = None
    user.pin_failed_attempts = 0
    user.pin_locked_until = None
    await log_action(db, actor_id=director.id, action="user.payment_pin_reset", entity_type="user", entity_id=str(user.id),
                     new_value={"role": user.role.value})
    await send_notification(db, user_id=user.id, title="Payment PIN reset",
                            body="A director reset your payment PIN. Open the app and set a new 4-digit PIN before your next payment.",
                            type=NotificationType.INFO)
    await db.flush()
    await invalidate_user_cache(str(user.id))
    return {"message": "Payment PIN reset. They will be asked to set a new one."}


@router.post("/{user_id}/reset-withdrawal-password")
async def reset_withdrawal_password(user_id: str, body: ResetKind, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Clears the person's withdrawal password (and any lockout). They set a new one themselves in the app."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    from app.core.dependencies import invalidate_user_cache
    user.withdrawal_password_hash = None
    user.withdrawal_password_failed_attempts = 0
    user.withdrawal_password_locked_until = None
    await log_action(db, actor_id=director.id, action="user.withdrawal_password_reset", entity_type="user", entity_id=str(user.id),
                     new_value={"role": user.role.value})
    await send_notification(db, user_id=user.id, title="Withdrawal password reset",
                            body="A director reset your withdrawal password. Open the app and set a new one before your next withdrawal.",
                            type=NotificationType.INFO)
    await db.flush()
    await invalidate_user_cache(str(user.id))
    return {"message": "Withdrawal password reset. They will be asked to set a new one."}


def _watch_manual_money(kind: str, kobo: int, director, user=None) -> None:
    """Every manual DEBIT and every manual CREDIT at or above MANUAL_MONEY_ALERT_NAIRA emails the operators: this is the one
    place a single compromised director account could move money, so none of it should happen silently."""
    from app.core.config import settings as _s
    if kind == "credit" and kobo < _s.MANUAL_MONEY_ALERT_NAIRA * 100:
        return
    from app.services.security_signals import record_soon
    record_soon(f"manual_{kind}", str(director.id), each_event=True, severity="warning", category="fraud",
                title=f"Manual {kind} of ₦{kobo / 100:,.2f} by director {director.full_name}",
                detail={"director": director.full_name, "director_id": str(director.id), "amount_naira": kobo / 100,
                        **({"account": user.full_name} if user is not None else {})})


async def enforce_manual_credit_cap(db: AsyncSession, kobo: int) -> None:
    """The director-set ceiling (Business Settings > Wallet) on one manual credit. Shared by customer and officer funding."""
    from app.services.settings_service import get_config_int
    cap = await get_config_int(db, "max_manual_credit_kobo", 500_000_000)
    if kobo > cap:
        raise HTTPException(status_code=400, detail=f"A single manual credit cannot be more than ₦{cap / 100:,.0f}. This limit is set in Business Settings.")


class FundBody(BaseModel):
    amount_naira: float = Field(gt=0, le=100_000_000)
    reason: str = Field(min_length=5, max_length=300)
    pin: str


@router.post("/{user_id}/fund-wallet")
async def fund_wallet(user_id: str, body: FundBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    kobo = int(round(body.amount_naira * 100))
    await enforce_manual_credit_cap(db, kobo)
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)   # a customer OR an officer: officers have a virtual account too
    _watch_manual_money("credit", kobo, director, user)
    wallet = await get_or_create_wallet(db, user.id)
    ref = f"MANUAL-{uuid.uuid4().hex[:12].upper()}"
    with funding_authority("director"):    # a signed-in director, PIN checked above; the audit line below is what the watcher looks for
        tx = await credit_wallet(
            db, wallet=wallet, amount_kobo=kobo, category=TxCategory.WALLET_FUNDING, reference=ref,
            description=f"Manual funding by director: {body.reason.strip()}", initiated_by=director.id,
        )
    await log_action(db, actor_id=director.id, action="wallet.manual_funding", entity_type="user", entity_id=str(user.id),
                     new_value={"amount_kobo": kobo, "reason": body.reason.strip(), "reference": ref})
    await send_notification(
        db, user_id=user.id, title="Wallet funded",
        body=f"₦{body.amount_naira:,.2f} was added to your wallet.", type=NotificationType.INFO, deep_link_url="/wallet",
    )
    return {"message": "Wallet funded", "reference": ref, "balance_kobo": tx.balance_after_kobo}


@router.post("/{user_id}/debit-wallet")
async def debit_wallet_manually(user_id: str, body: FundBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Takes money OUT of a customer's wallet (a correction, a chargeback, money paid out by hand ...).
    Same guards as manual funding: director PIN, a written reason, audit log, customer notified.
    It can never take the wallet below zero. Recorded as its own transaction type so it is never
    mistaken for a service charge or a withdrawal in reports."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    kobo = int(round(body.amount_naira * 100))
    _watch_manual_money("debit", kobo, director, user)
    wallet = await get_or_create_wallet(db, user.id)
    ref = f"MANUAL-DEBIT-{uuid.uuid4().hex[:12].upper()}"
    tx = await debit_wallet(
        db, wallet=wallet, amount_kobo=kobo, category=TxCategory.MANUAL_DEBIT, reference=ref,
        description=f"Manual debit by director: {body.reason.strip()}", initiated_by=director.id,
    )
    await log_action(db, actor_id=director.id, action="wallet.manual_debit", entity_type="user", entity_id=str(user.id),
                     new_value={"amount_kobo": kobo, "reason": body.reason.strip(), "reference": ref})
    await send_notification(
        db, user_id=user.id, title="Wallet debited",
        body=f"₦{body.amount_naira:,.2f} was deducted from your wallet. Reason: {body.reason.strip()}",
        type=NotificationType.WARNING, deep_link_url="/wallet",
    )
    return {"message": "Wallet debited", "reference": ref, "balance_kobo": tx.balance_after_kobo}


class FreezeBody(BaseModel):
    reason: str = Field(min_length=3, max_length=200)
    pin: str


class UnfreezeBody(BaseModel):
    pin: str


@router.post("/{user_id}/freeze-wallet")
async def freeze_wallet(user_id: str, body: FreezeBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Director freezes a wallet by hand. Nothing can be spent or sent from it until it is unfrozen. The customer sees a notice and a WhatsApp button for support."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    wallet = await get_or_create_wallet(db, user.id)
    if wallet.is_frozen:
        raise HTTPException(status_code=409, detail="This wallet is already frozen")
    wallet.is_frozen, wallet.frozen_reason, wallet.frozen_at, wallet.frozen_by_system = True, "director", datetime.now(timezone.utc), False
    await log_action(db, actor_id=director.id, action="wallet.frozen_by_director", entity_type="user", entity_id=str(user.id), new_value={"reason": body.reason.strip()})
    await send_notification(db, user_id=user.id, title="Your account is frozen", body="Your account is frozen. Please contact support.", type=NotificationType.WARNING)
    return {"message": "Wallet frozen"}


@router.post("/{user_id}/unfreeze-wallet")
async def unfreeze_wallet(user_id: str, body: UnfreezeBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Opens a frozen wallet again (including one the system froze) and clears the fund-guard alert for it."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    wallet = await get_or_create_wallet(db, user.id)
    if not wallet.is_frozen:
        raise HTTPException(status_code=409, detail="This wallet is not frozen")
    was = wallet.frozen_reason
    wallet.is_frozen, wallet.frozen_reason, wallet.frozen_at, wallet.frozen_by_system = False, None, None, False
    await log_action(db, actor_id=director.id, action="wallet.unfrozen_by_director", entity_type="user", entity_id=str(user.id), new_value={"was": was})
    await send_notification(db, user_id=user.id, title="Your account is open again", body="Your account is no longer frozen. Thank you for your patience.", type=NotificationType.INFO)
    await db.flush()
    try:
        from app.services.alert_service import resolve_alert
        await resolve_alert(f"fund-guard:{wallet.id}", note=f"unfrozen by {director.full_name}")
    except Exception:  # noqa: BLE001
        pass
    return {"message": "Wallet unfrozen"}


async def _risk(db: AsyncSession, user: User) -> dict:
    wallet = await get_or_create_wallet(db, user.id)
    cards = (await db.execute(select(ContributionCard).where(ContributionCard.owner_id == user.id))).scalars().all()
    open_w = (await db.execute(select(Withdrawal).where(
        Withdrawal.customer_id == user.id,
        Withdrawal.status.in_([WithdrawalStatus.PENDING, WithdrawalStatus.CLAIMED])))).scalars().all()
    card_kobo = sum(int(c.total_contributed_kobo or 0) for c in cards)
    active_cards = [c for c in cards if c.status == CardStatus.ACTIVE]
    money = int(wallet.balance_kobo or 0) + card_kobo
    owed = 0
    pending_payouts = 0
    if user.role == UserRole.OFFICER and user.officer_type == "affiliated":
        from app.services import officer_earnings_service as oes
        bal = await oes.balance(db, user.id)
        owed, pending_payouts = bal["available_kobo"], bal["pending_payout_kobo"]
        money += owed + pending_payouts
    hard = bool(user.is_test) or (money == 0 and not open_w)
    return {
        "role": user.role.value, "commission_owed_kobo": owed + pending_payouts,
        "id": str(user.id), "full_name": user.full_name, "phone_number": user.phone_number, "is_test": bool(user.is_test),
        "wallet_balance_kobo": int(wallet.balance_kobo or 0),
        "card_balance_kobo": card_kobo,
        "cards_total": len(cards), "cards_active": len(active_cards),
        "unpaid_withdrawals": [{"id": str(w.id), "amount_kobo": int(w.amount_kobo), "status": w.status.value} for w in open_w],
        "mode": "delete" if hard else "archive",
        "blocked": (bool(open_w) or pending_payouts > 0) and not user.is_test,
        "explain": (
            "This account will be erased completely and the phone number can be used again."
            if hard else
            "This person has money history. Every personal detail is erased from the whole system — name, phone, bank details, photos, documents, devices, messages and the login — and the phone number can be used again. Only anonymous money records stay, for your books."
        ),
    }


@router.get("/{user_id}/delete-preview")
async def delete_preview(user_id: str, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    return await _risk(db, await _person(db, user_id))


class DeleteBody(BaseModel):
    confirm_name: str
    pin: str
    acknowledge_money: bool = False


@router.post("/{user_id}/delete")
async def delete_customer(user_id: str, body: DeleteBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    user = await _person(db, user_id)
    if body.confirm_name.strip().lower() != (user.full_name or "").strip().lower():
        raise HTTPException(status_code=400, detail="Type the person's full name exactly to confirm.")
    await check_pin(db, director, body.pin)
    risk = await _risk(db, user)
    if risk["blocked"]:
        raise HTTPException(status_code=409, detail="This account has unpaid withdrawals or payout requests. Settle or reject them first.")
    money = risk["wallet_balance_kobo"] + risk["card_balance_kobo"] + risk.get("commission_owed_kobo", 0)
    if money > 0 and not user.is_test and not body.acknowledge_money:
        raise HTTPException(status_code=409, detail="This customer still holds money. Tick the acknowledgement to continue.")
    name = user.full_name
    if user.role == UserRole.OFFICER:
        # Customers must stop earning commission for an officer who is leaving, and the officer stops being 'affiliated'.
        await db.execute(text("UPDATE users SET commission_officer_id = NULL WHERE commission_officer_id = :i"), {"i": user.id})
        user.officer_type = None
    from app.services.erasure_service import erase_account
    # One engine for every delete: removes the person from every table, files and login, keeps only anonymous money
    # records, then re-scans the database and tells the director whether anything still mentions them.
    result, report = await erase_account(db, user, director_id=director.id, hard_preferred=(risk["mode"] == "delete"))
    await db.commit()
    return {
        "message": f"{name} was {result}" + ("" if report["verified_clean"] else " — a few leftovers need a look, see details"),
        "result": result,
        "verified_clean": report["verified_clean"],
        "report": report,
    }


# ── Identity services: delete with a warning ───────────────────────
async def _service_info(db: AsyncSession, service_id: uuid.UUID):
    from app.models.identity_service import IdentityService, IdentityServiceRequest, IdentityServiceNotifyRequest
    svc = await db.get(IdentityService, service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    reqs = (await db.execute(select(func.count(IdentityServiceRequest.id)).where(IdentityServiceRequest.service_id == service_id))).scalar_one()
    waiting = (await db.execute(select(func.count(IdentityServiceNotifyRequest.id)).where(IdentityServiceNotifyRequest.service_id == service_id))).scalar_one()
    return svc, int(reqs), int(waiting)


@router.get("/identity-services/{service_id}/delete-preview")
async def service_delete_preview(service_id: uuid.UUID, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    svc, reqs, waiting = await _service_info(db, service_id)
    return {"id": str(svc.id), "name": getattr(svc, "name", None) or svc.category.value, "requests": reqs,
            "waiting_customers": waiting, "can_delete": reqs == 0,
            "explain": "Customers have already used this service, so it can only be switched off." if reqs else
                       "No one has used this service. It can be removed; customers waiting for it are dropped."}


class ServiceDeleteBody(BaseModel):
    pin: str


@router.post("/identity-services/{service_id}/delete")
async def service_delete(service_id: uuid.UUID, body: ServiceDeleteBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    await check_pin(db, director, body.pin)
    svc, reqs, _ = await _service_info(db, service_id)
    if reqs:
        raise HTTPException(status_code=409, detail="Customers have used this service. Switch it off instead of deleting it.")
    await db.execute(text("DELETE FROM identity_service_notify_requests WHERE service_id = :s"), {"s": str(service_id)})
    await db.delete(svc)
    await log_action(db, actor_id=director.id, action="identity_service.deleted", entity_type="identity_service", entity_id=str(service_id))
    await db.flush()
    return {"message": "Service removed"}


# ── Helping someone who cannot pass KYC ─────────────────────────────────────
# The usual cause: the name on the account is a nickname, so it does not match the NIN. A director can look the NIN up
# for them, see both names side by side, correct the account name, and (if needed) complete the verification for them.
# Every step needs the director's PIN where it changes something, and is written to the audit log.
from fastapi import Request
from app.core.limiter import limiter


class KycLookupBody(BaseModel):
    nin: str


@router.get("/{user_id}/kyc")
async def kyc_status(user_id: str, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    user = await _person(db, user_id)
    wallet = await get_or_create_wallet(db, user.id)
    return {
        "full_name": user.full_name, "kyc_complete": bool(user.kyc_complete), "kyc_completed_at": user.kyc_completed_at.isoformat() if user.kyc_completed_at else None,
        "nin_last4": user.nin_last4, "account_name": user.account_name, "bank_name": user.bank_name,
        "virtual_account_name": getattr(wallet, "virtual_account_name", None), "has_virtual_account": bool(wallet.virtual_account_number),
    }


@router.post("/{user_id}/kyc/lookup")
@limiter.limit("10/minute")
async def kyc_lookup(request: Request, user_id: str, body: KycLookupBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Look the customer's NIN up and show the name on it next to the name on their account."""
    from app.api.v1.routes.kyc import lookup_nin_name
    from app.services import kyc_flow
    from app.verification.normalize import mask_id
    user = await _person(db, user_id)
    if user.kyc_complete:
        raise HTTPException(status_code=409, detail="This person is already verified.")
    uid, registered = user.id, user.full_name
    fields, verified_name = await lookup_nin_name(db, body.nin, user_id=user.id)
    ok = kyc_flow.names_match(registered, verified_name)
    proof = kyc_flow.make_proof(user_id=str(uid), kind="nin", number=fields["nin"], name=verified_name, name_ok=ok)
    return {"verified_name": verified_name, "registered_name": registered, "name_matches": ok, "id_masked": mask_id(fields["nin"]), "proof": proof}


class CorrectNameBody(BaseModel):
    new_name: str = Field(min_length=3, max_length=200)
    reason: str = Field(min_length=5, max_length=300)
    pin: str


@router.post("/{user_id}/kyc/correct-name")
async def correct_name(user_id: str, body: CorrectNameBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Change the name on an UNVERIFIED account (e.g. a nickname -> the legal name). Once someone is verified their name is
    locked to the verified one, so this refuses."""
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    if user.kyc_complete:
        raise HTTPException(status_code=409, detail="This person is already verified, so their name is locked to the verified name.")
    new_name = " ".join(body.new_name.split())
    old_name = user.full_name
    if new_name.lower() == (old_name or "").lower():
        raise HTTPException(status_code=400, detail="That is already the name on the account.")
    user.full_name = new_name
    wallet = await get_or_create_wallet(db, user.id)
    await log_action(db, actor_id=director.id, action="user.name_corrected", entity_type="user", entity_id=str(user.id),
                     old_value={"full_name": old_name}, new_value={"full_name": new_name, "reason": body.reason.strip()})
    await send_notification(db, user_id=user.id, title="Your name was corrected",
                            body=f"Your account name is now {new_name}. You can now try your identity verification again.",
                            type=NotificationType.INFO, deep_link_url="/kyc")
    await db.flush()
    from app.core.dependencies import invalidate_user_cache
    await invalidate_user_cache(str(user.id))
    return {"full_name": new_name, "note": (
        "Their virtual account number was opened in the old name and stays that way." if wallet.virtual_account_number else None)}


class ChangePhoneBody(BaseModel):
    new_phone: str = Field(min_length=7, max_length=20)
    reason: str = Field(min_length=5, max_length=300)
    pin: str


@router.post("/{user_id}/change-phone")
async def change_phone(user_id: str, body: ChangePhoneBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Change the phone number a person signed up with, at any time (verified or not). The sign-in login uses the phone
    number, so the login is changed too; their password and sessions stay as they are."""
    from app.utils.supabase_admin_client import supabase_admin_request
    await check_pin(db, director, body.pin)
    user = await _person(db, user_id)
    new = "".join(body.new_phone.split())
    if not new.isdigit() or not (10 <= len(new) <= 15):
        raise HTTPException(status_code=400, detail="Enter the phone number using digits only, for example 08012345678.")
    old = user.phone_number
    if new == old:
        raise HTTPException(status_code=400, detail="That is already their phone number.")
    taken = (await db.execute(select(User.id).where(User.phone_number == new, User.id != user.id))).first()
    if taken:
        raise HTTPException(status_code=409, detail="Another account already uses that phone number.")
    # login first: if it fails nothing in the database has changed yet
    await supabase_admin_request(
        "PUT", f"/auth/v1/admin/users/{user.id}",
        json={"email": f"{new}@monieking.app", "email_confirm": True, "user_metadata": {"phone": new}},
        failure_detail="Could not update the sign-in login. Nothing was changed — please try again.",
    )
    user.phone_number = new
    await db.execute(text("UPDATE pending_offline_customers SET phone_number = :n WHERE phone_number = :o AND claimed_at IS NULL"), {"n": new, "o": old})
    await log_action(db, actor_id=director.id, action="user.phone_changed", entity_type="user", entity_id=str(user.id),
                     old_value={"phone_number": old}, new_value={"phone_number": new, "reason": body.reason.strip()})
    await send_notification(db, user_id=user.id, title="Your phone number was updated",
                            body=f"Your MonieKing phone number is now {new}. Use it to sign in.", type=NotificationType.INFO)
    await db.flush()
    from app.core.dependencies import invalidate_user_cache
    await invalidate_user_cache(str(user.id))
    return {"phone_number": new, "message": "Phone number updated. They sign in with the new number and the same password."}


class KycCompleteBody(BaseModel):
    nin: str
    proof: str
    pin: str


@router.post("/{user_id}/kyc/complete")
@limiter.limit("10/minute")
async def kyc_complete(request: Request, user_id: str, body: KycCompleteBody, director: DirectorOnly, db: AsyncSession = Depends(get_db)):
    """Finish the verification for the person, after the lookup showed the NIN name matches the account name."""
    from app.api.v1.routes.kyc import finish_nin_kyc
    from app.services import kyc_flow
    from app.verification.normalize import InputError, normalize_inputs
    user = await _person(db, user_id)
    if user.kyc_complete:
        raise HTTPException(status_code=409, detail="This person is already verified.")
    try:
        number = normalize_inputs("nin", {"nin": body.nin})["nin"]
    except InputError as e:
        raise HTTPException(status_code=422, detail=str(e))
    proof = kyc_flow.read_proof(body.proof, user_id=str(user.id), kind="nin", number=number)
    if not proof.get("ok"):
        raise HTTPException(status_code=422, detail="The name on that NIN still does not match the account name. Correct the name first, then look the NIN up again.")
    await check_pin(db, director, body.pin)
    await finish_nin_kyc(db, user.id, number, proof["n"], actor_id=director.id, assisted=True)
    return {"message": "Verification completed", "verified_name": proof["n"]}

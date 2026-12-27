"""User management routes."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from sqlalchemy import func

from app.core.database import get_db
from app.core.limiter import limiter
from app.core.access import forbid_other_people_for_service_worker
from app.core.dependencies import CurrentUser, DirectorOnly, DirectorOrAdmin, invalidate_user_cache
from app.core.security import hash_password, hash_withdrawal_password
from app.core.config import get_settings
from app.models.user import User, UserRole, UserStatus, LocationConsentStatus
from app.models.wallet import Wallet
from app.models.card import ContributionCard
from app.models.withdrawal import Withdrawal, WithdrawalStatus
from app.schemas.user import (
    UserResponse, CreateOfficerRequest, CreateDirectorRequest, UpdateUserStatusRequest,
    RegisterCustomerRequest, OfficerRegisterCustomerRequest, LocationUpdateRequest, UpdateBankDetailsRequest,
    UpdateSmsAlertsRequest,
)
from app.services.wallet_service import get_or_create_wallet
from app.services.user_service import resolve_user, build_user_response, build_user_responses
from app.integrations.monnify import get_payment_provider
from app.utils.audit import log_action
from app.utils.supabase_auth import create_supabase_auth_user
from app.utils.geo import nearest_nigerian_state

settings = get_settings()

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserResponse)
async def get_my_profile(current_user: CurrentUser, db: AsyncSession = Depends(get_db)):
    # Shared with /auth/login, /auth/register, /auth/refresh — see
    # build_user_response's docstring in user_service.py for why this
    # can't just be UserResponse.model_validate(current_user).
    #
    # This is the endpoint the app calls on every page load to learn "who am I and what have I finished", so it
    # must NEVER answer from the 30-second user cache. A request that read the row just before someone set their
    # PIN (or finished KYC) can write the old row back into the cache AFTER set-pin cleared it; /me then reported
    # "no PIN yet" and the set-up banner came back on refresh. One primary-key read here makes /me always current.
    fresh = await db.get(User, current_user.id)
    if fresh is not None:
        # Drop any stale copy so the next request rebuilds it from the row we just read.
        await invalidate_user_cache(str(current_user.id))
    return await build_user_response(db, fresh or current_user)


@router.patch("/me", response_model=UserResponse)
async def update_my_profile(
    updates: dict,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Update own non-sensitive profile fields.

    SECURITY (audit finding): bank_name/bank_code/account_number/
    account_name used to be in the `allowed` set below — meaning ANY
    authenticated user could redirect their own payout account with a
    single unauthenticated PATCH call here, completely bypassing
    /me/bank-details' withdrawal-password check, account-name
    verification, and security notification. Those fields now go
    through that dedicated endpoint exclusively — this one no longer
    accepts them at all, not even to reject them gracefully; they're
    just not in `allowed`, so they're silently ignored like any other
    unrecognized key, same as before this endpoint existed.
    """
    import re
    allowed = {"next_of_kin_name", "next_of_kin_phone", "state_of_residence", "email"}
    clean: dict = {}
    for key, value in updates.items():
        if key not in allowed:
            continue
        value = (value or "").strip() if isinstance(value, str) or value is None else value
        if key == "next_of_kin_phone" and value:
            digits = re.sub(r"\D", "", value)
            if digits.startswith("234") and len(digits) == 13:
                digits = "0" + digits[3:]
            if not re.fullmatch(r"0\d{10}", digits):
                raise HTTPException(status_code=422, detail="Next of kin phone must be an 11-digit Nigerian number")
            value = digits
        if key == "next_of_kin_name" and value and len(value) < 2:
            raise HTTPException(status_code=422, detail="Enter the next of kin's full name")
        clean[key] = value or None
    # current_user may be the cached (detached) object — change a real session-attached row so it persists
    user = await db.get(User, current_user.id)
    for key, value in clean.items():
        setattr(user, key, value)
    await db.flush()
    await invalidate_user_cache(str(user.id))
    return await build_user_response(db, user)


@router.get("/banks")
async def list_banks(current_user: CurrentUser):
    """Bank picker list for registration and the bank-details editor."""
    from app.integrations.monnify import get_payment_provider
    provider = get_payment_provider()
    try:
        banks = await provider.get_banks()
    except Exception as e:
        print(f"[users] Bank list fetch failed: {e}")
        raise HTTPException(status_code=502, detail="Could not load the bank list right now. Please try again shortly.")
    return [{"name": b.get("name"), "code": b.get("code")} for b in banks if b.get("code")]


@router.get("/resolve-bank-account")
@limiter.limit("30/minute")
async def resolve_bank_account(
    request: Request,
    current_user: CurrentUser,
    bank_code: str,
    account_number: str,
):
    """
    Verifies a bank account and returns the real account holder name —
    customers never type their own account name, closing off a class of
    mistake (and abuse) where the name on file doesn't match the account.
    """
    from app.integrations.monnify import get_payment_provider
    provider = get_payment_provider()
    try:
        account_name = await provider.resolve_account_name(account_number, bank_code)
    except ValueError as e:
        # Raised deliberately by resolve_account_name with a safe, user-facing message
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[users] Bank account resolution failed: {e}")
        raise HTTPException(status_code=502, detail="Could not verify this account right now. Please try again.")
    return {"account_name": account_name}


@router.get("/{user_id}", response_model=UserResponse)
async def get_user_by_id(
    user_id: str,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Fetch a single user by ID — used instead of over-fetching a full list
    just to find one record (e.g. a customer detail page)."""
    user_role = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)

    target = await resolve_user(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    # Same access rules as the list endpoint: officers only see customers
    # currently in THEIR zone (or themselves); customers only see
    # themselves; directors/admins see everyone. This is zone-based, not
    # managing_officer_id-based — that field stays purely as a "who
    # originally registered them" historical record. See
    # 012_zone_coverage.sql for why: whoever currently covers a
    # customer's zone is who can act on them, which changes as directors
    # reassign zone coverage day to day.
    forbid_other_people_for_service_worker(current_user, target.id)
    if user_role == "customer" and target.id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    if user_role == "officer" and target.id != current_user.id:
        if not current_user.zone_id or target.zone_id != current_user.zone_id:
            raise HTTPException(status_code=403, detail="Access denied")

    return await build_user_response(db, target)


@router.get("", response_model=list[UserResponse])
async def list_users(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
    role: str | None = None,
    status_filter: str | None = None,
    card_type: str | None = None,   # "regular" | "food" — customers holding at least one card of this type
    search: str | None = None,      # name or phone contains
    page: int = 1,
    page_size: int = 20,
):
    user_role = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    if user_role not in ("admin", "director", "officer"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    query = select(User)
    if role:
        query = query.where(User.role == role)
    if status_filter:
        query = query.where(User.status == status_filter)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.where(User.full_name.ilike(term) | User.phone_number.ilike(term))
    if card_type:
        from app.models.card import ContributionCard
        query = query.where(
            User.id.in_(select(ContributionCard.owner_id).where(ContributionCard.card_type == card_type))
        )

    # Officers only see customers currently in their zone — not a fixed
    # managing_officer_id set. An officer with no zone (unassigned that
    # day) correctly sees nobody, rather than matching other unassigned
    # customers by coincidence.
    if user_role == "officer":
        if not current_user.zone_id:
            from sqlalchemy import false
            query = query.where(false())
        else:
            query = query.where(User.zone_id == current_user.zone_id)

    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    # build_user_responses batch-fixes the same zone_name gap as
    # build_user_response (see its docstring) — this list endpoint used
    # to return raw ORM rows straight through response_model, which
    # meant zone_name was always null for every officer/customer in
    # every list view.
    return await build_user_responses(db, list(result.scalars().all()))


class CustomerCreatedResponse(UserResponse):
    """The new customer plus the one-time password to hand to them. Shown ONCE; it is never stored in plain text."""
    temporary_password: str | None = None


@router.post("/customers", response_model=CustomerCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_customer(
    body: OfficerRegisterCustomerRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    """Officers and admins register manual cash customers."""
    import httpx, uuid as _uuid

    user_role = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    if user_role not in ("officer", "admin", "director"):
        raise HTTPException(status_code=403, detail="Access denied")

    # An officer with no zone can't be attributed anywhere meaningful — a
    # customer registered this way would end up zone-less (per the comment
    # further down where zone_id gets set from current_user.zone_id),
    # invisible to zone-scoped officer listings and untracked in any
    # zone's coverage/statistics. Block at the source rather than let a
    # zone-less customer get created and discovered later.
    if user_role == "officer" and not current_user.zone_id:
        raise HTTPException(
            status_code=403,
            detail="You are not assigned to a zone yet. Contact your director before registering customers.",
        )

    existing = await db.execute(select(User).where(User.phone_number == body.phone_number))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Phone number already registered")

    # ── Step 1: Create Supabase auth account (generates the UUID auth.users needs) ──
    from app.utils.supabase_admin_client import supabase_admin_request

    # The password is always the default (phone number + MK), whatever the form sent: the customer is told to
    # change it the first time they log in with it (see must_change_password).
    from app.services.default_password import new_temporary_password
    initial_password = new_temporary_password()   # random; shown once to the officer in the response (finding S-14)
    customer_email = f"{body.phone_number}@monieking.app"
    resp = await supabase_admin_request(
        "POST",
        "/auth/v1/admin/users",
        json={
            "email": customer_email,
            "password": initial_password,
            "email_confirm": True,
            "user_metadata": {"full_name": body.full_name, "phone": body.phone_number},
        },
        failure_detail="Could not create this customer's account right now. Please try again.",
    )

    auth_user = resp.json()
    customer_id = _uuid.UUID(auth_user["id"])

    # ── Step 2: Create platform user record with the same UUID ──
    customer = User(
        id=                       customer_id,
        role=                     UserRole.CUSTOMER,
        full_name=                body.full_name,
        phone_number=             body.phone_number,
        bank_name=                body.bank_name,
        bank_code=                body.bank_code,
        account_number=           body.account_number,
        account_name=             body.account_name,
        next_of_kin_name=         body.next_of_kin_name,
        next_of_kin_phone=        body.next_of_kin_phone,
        status=                   UserStatus.ACTIVE,
        is_manual_customer=       True,
        managing_officer_id=      current_user.id if user_role == "officer" else None,
        # An affiliated officer who registers a customer starts as that customer's commission officer; the director can change it.
        commission_officer_id=    current_user.id if (user_role == "officer" and getattr(current_user, "officer_type", None) == "affiliated") else None,
        # Who can actually manage this customer going forward is
        # zone-based, not tied to whichever officer happened to register
        # them — see 012_zone_coverage.sql. If the registering officer
        # currently has no zone (rare — an unassigned officer shouldn't
        # really be able to register customers, but nothing blocks it),
        # the customer is created zone-less until a director assigns one.
        zone_id=                  current_user.zone_id if user_role == "officer" else None,
        created_by=               current_user.id,
        login_password_hash=      hash_password(initial_password),
        must_change_password=     True,
        withdrawal_password_hash= hash_withdrawal_password(body.withdrawal_password) if body.withdrawal_password else None,
    )
    db.add(customer)
    try:
        await db.flush()
    except Exception:
        # Do not leave a login behind with no profile: it would block every later attempt for this phone number.
        try:
            await supabase_admin_request("DELETE", f"/auth/v1/admin/users/{customer_id}", ok_statuses=(200, 204), not_found_ok=True)
        except Exception:  # noqa: BLE001
            pass
        raise

    # Wallet + immediate account provisioning — same as self-registration,
    # capped/unverified until KYC raises the limit, never gated on it.
    wallet = await get_or_create_wallet(db, customer.id)
    try:
        from app.integrations.monnify import get_payment_provider
        provider = get_payment_provider()
        account = await provider.create_reserved_account(
            account_reference= f"MK-CUST-{customer.id.hex[:8].upper()}",
            account_name=      customer.full_name,
            customer_email=    f"{customer.phone_number}@monieking.app",
            customer_name=     customer.full_name,
        )
        wallet.virtual_account_number = account.account_number
        wallet.virtual_account_bank   = account.bank_name
        wallet.virtual_account_ref    = account.account_reference
        await db.flush()
    except Exception as e:
        print(f"Monnify VA creation failed (non-fatal): {e}")

    try:
        from app.services.offline_import import claim_for_user
        async with db.begin_nested():
            await claim_for_user(db, customer)
    except Exception as e:
        print(f"[offline-claim] failed (non-fatal): {e}")

    await log_action(
        db, actor_id=current_user.id, action="customer.registered_by_officer",
        entity_type="user", entity_id=str(customer.id),
        new_value={"full_name": customer.full_name, "phone_number": customer.phone_number},
        ip_address=request.client.host if request and request.client else None,
    )
    created = await build_user_response(db, customer)
    return CustomerCreatedResponse(**created.model_dump(), temporary_password=initial_password)


@router.post("/officers", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_officer(
    body: CreateOfficerRequest,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    """Directors create Officer accounts."""
    # Check phone uniqueness
    existing = await db.execute(select(User).where(User.phone_number == body.phone_number))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Phone number already registered")

    # Create the real Supabase Auth login FIRST — without this, the officer
    # row exists but can never actually sign in (same bug class as the
    # director-login issue found earlier).
    officer_id = await create_supabase_auth_user(
        email=     f"{body.phone_number}@monieking.app",
        password=  body.password,
        full_name= body.full_name,
        phone=     body.phone_number,
    )

    officer = User(
        id=           officer_id,
        role=         UserRole.OFFICER,
        full_name=    body.full_name,
        phone_number= body.phone_number,
        zone_id=      body.zone_id,
        officer_type= body.officer_type,
        officer_commission_percent= body.commission_percent if body.officer_type == "affiliated" else None,
        created_by=   director.id,
        status=       UserStatus.ACTIVE,
        login_password_hash=      hash_password(body.password),
        # No placeholder withdrawal password (it used to be phone number + "MK", which anyone could guess).
        # The officer sets their own the first time they need one (POST /auth/set-withdrawal-password).
        withdrawal_password_hash= None,
    )
    db.add(officer)
    await db.flush()

    # Wallet + immediate account provisioning — same as customers.
    wallet = await get_or_create_wallet(db, officer.id)
    try:
        from app.integrations.monnify import get_payment_provider
        provider = get_payment_provider()
        account = await provider.create_reserved_account(
            account_reference= f"MK-OFF-{officer.id.hex[:8].upper()}",
            account_name=      officer.full_name,
            customer_email=    f"{officer.phone_number}@monieking.app",
            customer_name=     officer.full_name,
        )
        wallet.virtual_account_number = account.account_number
        wallet.virtual_account_bank   = account.bank_name
        wallet.virtual_account_ref    = account.account_reference
        await db.flush()
    except Exception as e:
        print(f"Monnify VA creation failed for officer {officer.id} (non-fatal): {e}")

    await log_action(
        db, actor_id=director.id, action="officer.created",
        entity_type="user", entity_id=str(officer.id),
        new_value={"full_name": officer.full_name, "phone_number": officer.phone_number, "officer_type": officer.officer_type},
        ip_address=request.client.host if request else None,
    )
    return await build_user_response(db, officer)


@router.post("/directors", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_director(
    body: CreateDirectorRequest,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    """Directors and admins create other Director accounts. (The stale
    docstring this replaced claimed "Admin role no longer exists as a
    separate account type" — that's not true of the current schema:
    UserRole.ADMIN is very much still a real, distinct role, used by
    this exact endpoint's own access check and throughout the new admin
    CRM. Leaving the old claim in place would mislead the next person
    who reads this route.)"""
    existing = await db.execute(select(User).where(User.phone_number == body.phone_number))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Phone number already registered")

    new_director_id = await create_supabase_auth_user(
        email=     f"{body.phone_number}@monieking.app",
        password=  body.password,
        full_name= body.full_name,
        phone=     body.phone_number,
    )

    new_director = User(
        id=           new_director_id,
        role=         UserRole.DIRECTOR,
        full_name=    body.full_name,
        phone_number= body.phone_number,
        created_by=   director.id,
        status=       UserStatus.ACTIVE,
        login_password_hash= hash_password(body.password),
    )
    db.add(new_director)
    await db.flush()

    await log_action(
        db, actor_id=director.id, action="director.created",
        entity_type="user", entity_id=str(new_director.id),
        new_value={"full_name": new_director.full_name},
        ip_address=request.client.host if request else None,
    )
    return await build_user_response(db, new_director)


@router.patch("/{user_id}/status", response_model=UserResponse)
async def update_user_status(
    user_id: str,
    body: UpdateUserStatusRequest,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    """Director suspends or reactivates any user."""
    user = await resolve_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    old_status = user.status
    user.status = body.status
    await db.flush()
    await invalidate_user_cache(str(user.id))   # suspension must take effect immediately, not after up to 30s

    await log_action(
        db, actor_id=director.id, action="user.status_changed",
        entity_type="user", entity_id=str(user.id),
        old_value={"status": old_status.value},
        new_value={"status": body.status.value},
        ip_address=request.client.host if request else None,
    )
    return await build_user_response(db, user)


@router.delete("/me/account")
@limiter.limit("3/hour")
async def delete_my_account(
    request: Request,
    body: dict,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """
    A customer permanently deletes their OWN account (Google Play requires this to exist in the app).

    Safety rules, all checked before anything is touched:
      * customers only (staff accounts are removed by the director);
      * the person must type DELETE;
      * the wallet must be empty, with no unpaid withdrawals and no bill payment still in flight, so nobody can lose
        money or leave a half-finished purchase behind.
    The erasure itself is the same audited routine the director uses (erase_account): personal data is wiped, and
    money records that must be kept for the books are kept anonymously.
    """
    if current_user.role != UserRole.CUSTOMER:
        raise HTTPException(status_code=403, detail="Only customer accounts can be deleted here.")
    if str((body or {}).get("confirm", "")).strip().upper() != "DELETE":
        raise HTTPException(status_code=422, detail="Type DELETE to confirm.")

    from app.models.bill_payment import BillPaymentRequest, BillPaymentStatus
    wallet_kobo = (await db.execute(select(func.coalesce(func.sum(Wallet.balance_kobo), 0)).where(Wallet.owner_id == current_user.id))).scalar_one()
    open_withdrawals = (await db.execute(select(func.count(Withdrawal.id)).where(
        Withdrawal.customer_id == current_user.id, Withdrawal.status.in_([WithdrawalStatus.PENDING, WithdrawalStatus.CLAIMED])))).scalar_one()
    in_flight = (await db.execute(select(func.count(BillPaymentRequest.id)).where(
        BillPaymentRequest.customer_id == current_user.id,
        BillPaymentRequest.status.in_([BillPaymentStatus.PENDING_VALIDATION, BillPaymentStatus.VALIDATED, BillPaymentStatus.PENDING])))).scalar_one()
    if open_withdrawals:
        raise HTTPException(status_code=409, detail="You have a withdrawal that is not finished yet. Wait for it to be paid, then try again.")
    if in_flight:
        raise HTTPException(status_code=409, detail="You have a bill payment that is still being processed. Wait for it to finish, then try again.")
    if int(wallet_kobo or 0) > 0:
        raise HTTPException(status_code=409, detail="Your wallet still has money in it. Withdraw it first, then delete your account.")

    from app.services.erasure_service import erase_account
    uid = str(current_user.id)
    result, _report = await erase_account(
        db, current_user, director_id=current_user.id, hard_preferred=True,
        ip_address=request.client.host if request.client else None,
    )
    await db.commit()
    await invalidate_user_cache(uid)
    return {"message": "Your account has been deleted.", "result": result}


@router.delete("/{user_id}")
async def delete_user(
    user_id: str,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    """
    Permanently deletes a customer or officer — full removal from the
    database, not reversible. Unlike Suspend (which just locks them out
    until resolved), this actually erases the account.

    Only allowed for accounts with NO financial history — no contribution
    records, no withdrawals, no wallet transactions, nothing in the audit
    log. That's not an arbitrary restriction: those tables reference
    users.id without cascade, specifically so a real customer's financial
    trail can never accidentally vanish. An account with any real
    activity can only be Suspended, never deleted — this is meant for
    cleaning up accidental or test accounts, not erasing real customers.
    """
    user = await resolve_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if director.id == user.id:
        raise HTTPException(status_code=400, detail="You can't delete your own account")

    # SECURITY (finding S-11): this endpoint used to let an admin delete a DIRECTOR or another admin. Only people who
    # work with customers can be removed here; top-level accounts are never deletable through the API.
    if user.role in (UserRole.DIRECTOR, UserRole.ADMIN):
        raise HTTPException(status_code=403, detail="Director and admin accounts cannot be deleted from here.")

    from app.models.wallet import Wallet
    from app.models.withdrawal import Withdrawal, WithdrawalStatus
    wallet_kobo = (await db.execute(select(func.coalesce(func.sum(Wallet.balance_kobo), 0)).where(Wallet.owner_id == user.id))).scalar_one()
    open_withdrawals = (await db.execute(select(func.count(Withdrawal.id)).where(
        Withdrawal.customer_id == user.id, Withdrawal.status.in_([WithdrawalStatus.PENDING, WithdrawalStatus.CLAIMED])))).scalar_one()
    if open_withdrawals:
        raise HTTPException(status_code=409, detail="This person has unpaid withdrawals. Settle or reject them first.")
    if int(wallet_kobo or 0) > 0:
        raise HTTPException(status_code=409, detail="This account still holds money in its wallet. Pay it out or clear it first.")

    name = user.full_name
    from app.services.erasure_service import erase_account
    result, report = await erase_account(
        db, user, director_id=director.id, hard_preferred=True,
        ip_address=request.client.host if request and request.client else None,
    )
    await db.commit()
    return {
        "message": f"{name} has been permanently {result}",
        "result": result,
        "verified_clean": report["verified_clean"],
        "report": report,
    }


@router.get("/{user_id}/wallet-summary")
async def get_user_wallet_summary(
    user_id: str,
    director: DirectorOnly,
    db: AsyncSession = Depends(get_db),
):
    """Director-only: an officer's (or customer's) wallet balance and frozen flag. Read-only."""
    target = await resolve_user(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    wallet = await get_or_create_wallet(db, target.id)
    return {
        "wallet_balance_kobo": wallet.balance_kobo,
        "is_frozen": bool(wallet.is_frozen),
        "frozen_reason": wallet.frozen_reason, "frozen_by_system": bool(wallet.frozen_by_system),
        "commission_balance_kobo": int(getattr(target, "commission_balance_kobo", 0) or 0),
    }


@router.get("/{user_id}/overview")
async def get_customer_overview(
    user_id: str,
    director: DirectorOnly,
    db: AsyncSession = Depends(get_db),
):
    """
    Full financial detail for one customer: every card's contributed/withdrawn/
    available balance. Deliberately excludes the rendered 12x31 grid/graphic —
    numbers only.
    """
    customer = await resolve_user(db, user_id)
    if not customer:
        raise HTTPException(status_code=404, detail="User not found")

    wallet = await get_or_create_wallet(db, customer.id)

    cards_result = await db.execute(select(ContributionCard).where(ContributionCard.owner_id == customer.id))
    cards = cards_result.scalars().all()

    card_ids = [card.id for card in cards]

    # One query instead of two: previously this ran a separate grouped
    # SUM query AND fetched every withdrawal row individually — the sum
    # is fully derivable from the rows we're already fetching below, so
    # there's no need to ask the DB for it twice.
    all_withdrawals_result = await db.execute(
        select(Withdrawal).where(Withdrawal.card_id.in_(card_ids)).order_by(Withdrawal.requested_at.desc())
    )
    withdrawals_by_card: dict = {}
    for w in all_withdrawals_result.scalars().all():
        withdrawals_by_card.setdefault(w.card_id, []).append(w)

    card_overviews = []
    from app.services.card_figures import card_figures
    for card in cards:
        fig = card_figures(card.total_contributed_kobo, withdrawals_by_card.get(card.id, []))
        card_overviews.append({
            "id":                     str(card.id),
            "card_type":              card.card_type.value,
            "rate_kobo":              card.rate_kobo,
            "status":                 card.status.value,
            "created_at":             card.created_at,
            "total_days_contributed": card.total_days_contributed,
            "days_remaining":         372 - card.total_days_contributed,
            # Contributed = all ever paid onto the card; Withdrawn = PAID withdrawals only; Available = the difference (services/card_figures.py)
            "total_contributed_kobo": fig["contributed_kobo"],
            "total_withdrawn_kobo":   fig["withdrawn_kobo"],
            "pending_withdrawal_kobo": fig["pending_withdrawal_kobo"],
            "available_balance_kobo": fig["available_kobo"],
            "withdrawal_history": [
                {
                    "id":                    str(w.id),
                    "requested_amount_kobo": w.requested_amount_kobo,
                    "charge_kobo":           w.charge_kobo,
                    "net_payable_kobo":      w.net_payable_kobo,
                    "status":                w.status.value,
                    "requested_at":          w.requested_at,
                    "processed_at":          w.processed_at,
                }
                for w in withdrawals_by_card.get(card.id, [])
            ],
        })

    return {
        "profile": await build_user_response(db, customer),
        "wallet_balance_kobo": wallet.balance_kobo,
        "cards": card_overviews,
    }


@router.patch("/me/location", response_model=UserResponse)
async def update_my_location(
    body: LocationUpdateRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """
    One-time, consent-based location capture shown right after
    registration. `consent=false` (Skip) just records that the user was
    asked and declined — never blocks access to the app either way.
    """
    result = await db.execute(select(User).where(User.id == current_user.id))
    user = result.scalar_one()

    if body.consent and body.latitude is not None and body.longitude is not None:
        user.location_consent_status = LocationConsentStatus.GRANTED
        user.location_latitude = body.latitude
        user.location_longitude = body.longitude
        user.detected_state = nearest_nigerian_state(body.latitude, body.longitude)
    else:
        user.location_consent_status = LocationConsentStatus.DECLINED

    await db.flush()
    return user


@router.post("/me/avatar", response_model=UserResponse)
@limiter.limit("10/minute")
async def upload_avatar(
    request: Request,
    body: dict,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """
    Accepts a base64 data URL (data:image/jpeg;base64,...), uploads to the
    'avatars' bucket in Supabase Storage (public, created in migration
    006), and stores the resulting public URL. Overwrites any previous
    avatar for this user (same filename, upsert).
    """
    from app.utils.upload_guard import decode_upload, IMAGE_ONLY

    # Real file type from the bytes themselves, size checked before decoding (finding S-09).
    image_bytes, content_type, ext = decode_upload(
        body.get("image_base64", ""), max_bytes=3 * 1024 * 1024, allowed=IMAGE_ONLY,
    )

    filename = f"{current_user.id}.{ext}"
    from app.utils.supabase_admin_client import supabase_admin_request

    await supabase_admin_request(
        "POST",
        f"/storage/v1/object/avatars/{filename}",
        content=image_bytes,
        extra_headers={"Content-Type": content_type, "x-upsert": "true"},
        failure_detail="Could not upload image — please try again",
    )

    # current_user may be the cached (unattached) object — fetch a real
    # session-attached row before mutating, so this persists. Unlike
    # withdrawal_password_hash, avatar_url IS a cached field, so also
    # invalidate the cache — otherwise other requests could keep serving
    # the old avatar for up to the 30s TTL.
    user = await db.get(User, current_user.id)
    user.avatar_url = f"{settings.SUPABASE_URL}/storage/v1/object/public/avatars/{filename}"
    await db.flush()
    await invalidate_user_cache(str(user.id))
    return user





@router.patch("/me/bank-details", response_model=UserResponse)
async def update_bank_details(
    body: UpdateBankDetailsRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """
    Lets a customer change their registered bank account — e.g. the old
    one stopped working. Gated behind the withdrawal password, since
    this controls where future withdrawals get paid out to. (Biometric
    step-up was previously an alternative here — removed for now, per
    instruction, specifically for this endpoint: it's the single
    highest-value target for an attacker to redirect, so the fewer
    paths into it, the better, at least until biometrics has had a
    full pass on live deployment. KYC's own biometric option is
    unaffected — see UpdateBankDetailsRequest's docstring.)
    """
    from app.services.pin_service import check_pin
    await check_pin(db, current_user, body.pin, need_kyc=False)

    from app.integrations.monnify import get_payment_provider
    provider = get_payment_provider()
    try:
        verified_account_name = await provider.resolve_account_name(body.account_number, body.bank_code)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[users] Bank account resolution failed: {e}")
        raise HTTPException(status_code=502, detail="Could not verify this account right now. Please try again.")

    old_bank = current_user.bank_name
    # current_user may be the cached (unattached) object — fetch a real
    # session-attached row before mutating, so these persist.
    user = await db.get(User, current_user.id)
    user.bank_name      = body.bank_name
    user.bank_code      = body.bank_code
    user.account_number = body.account_number
    user.account_name   = verified_account_name
    await db.flush()
    await invalidate_user_cache(str(user.id))

    # This controls where future withdrawals get paid — if a withdrawal
    # password or biometric were ever compromised, this is exactly the
    # kind of change the real account owner needs to know about
    # immediately, not discover after money's already gone to the wrong
    # account. Previously this was only in the audit log, which nobody
    # notices in real time.
    from app.services.notification_service import send_notification
    from app.models.notification import NotificationType
    await send_notification(
        db, user_id=current_user.id,
        title="Bank account changed",
        body=f"Your withdrawal account was changed to {body.bank_name} ({body.account_number}). "
             f"If this wasn't you, contact your officer or a director immediately.",
        type=NotificationType.INFO,
    )

    await log_action(
        db, actor_id=current_user.id, action="user.bank_details_updated",
        entity_type="user", entity_id=str(current_user.id),
        old_value={"bank_name": old_bank},
        new_value={"bank_name": body.bank_name, "account_number": body.account_number},
    )
    return user


@router.post("/{officer_id}/unassign-zone")
async def unassign_officer_zone(
    officer_id: str,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
):
    """Removes an officer from their current zone without assigning them
    anywhere new — the zone becomes uncovered until a director assigns
    someone else."""
    from app.services.zone_service import unassign_officer
    officer = await resolve_user(db, officer_id)
    if not officer:
        raise HTTPException(status_code=404, detail="Officer not found")
    return await unassign_officer(db, officer.id, actor_id=director.id)


@router.get("/{officer_id}/zone-history")
async def get_officer_zone_history(
    officer_id: str,
    director: DirectorOrAdmin,
    db: AsyncSession = Depends(get_db),
    start_date: str | None = None,
    end_date: str | None = None,
):
    """Coverage history for one officer — powers the Officer Detail
    page's filterable history view."""
    from datetime import date
    from app.models.zone_assignment import ZoneAssignment

    officer = await resolve_user(db, officer_id)
    if not officer:
        raise HTTPException(status_code=404, detail="Officer not found")

    query = select(ZoneAssignment).where(ZoneAssignment.officer_id == officer.id)
    if start_date:
        query = query.where(ZoneAssignment.started_at >= date.fromisoformat(start_date))
    if end_date:
        query = query.where(ZoneAssignment.started_at <= date.fromisoformat(end_date))
    query = query.order_by(ZoneAssignment.started_at.desc())

    result = await db.execute(query)
    rows = result.scalars().all()

    director_ids = {r.assigned_by_director_id for r in rows if r.assigned_by_director_id}
    directors_result = await db.execute(select(User).where(User.id.in_(director_ids))) if director_ids else None
    director_names = {d.id: d.full_name for d in directors_result.scalars().all()} if directors_result else {}

    return [
        {
            "id": str(r.id),
            "zone_id": str(r.zone_id) if r.zone_id else None,
            "zone_name": r.zone_name,
            "started_at": r.started_at.isoformat(),
            "ended_at": r.ended_at.isoformat() if r.ended_at else None,
            "assigned_by_director_name": director_names.get(r.assigned_by_director_id),
        }
        for r in rows
    ]


@router.patch("/{user_id}/sms-alerts", response_model=UserResponse)
async def update_sms_alerts(
    user_id: str,
    body: UpdateSmsAlertsRequest,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db),
):
    """Enable or disable SMS notifications for a customer.
    Allowed for:
    - Customer themselves (managing their notifications)
    - Officers (with customer's consent, within their zone)
    - Directors and Admins
    """
    target = await resolve_user(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    user_role = current_user.role.value if hasattr(current_user.role, 'value') else str(current_user.role)
    forbid_other_people_for_service_worker(current_user, target.id)
    if user_role == "customer" and target.id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    if user_role == "officer":
        if not current_user.zone_id or target.zone_id != current_user.zone_id:
            raise HTTPException(status_code=403, detail="Access denied — customer is not in your zone")

    old_status = target.sms_alerts_enabled
    target.sms_alerts_enabled = body.enabled

    action_text = "activated" if body.enabled else "deactivated"
    await log_action(
        db,
        actor_id=current_user.id,
        action=f"sms_alerts_{action_text}",
        entity_type="user",
        entity_id=str(target.id),
        old_value={"sms_alerts_enabled": old_status},
        new_value={"sms_alerts_enabled": body.enabled},
    )

    await db.commit()
    await db.refresh(target)
    await invalidate_user_cache(target.id)

    return await build_user_response(db, target)


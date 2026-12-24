"""An officer standing in for a customer she manages ("acting as").

The customer is the member; the officer is the one at the screen. The cooperative's own endpoints take the customer's place
when the request carries `X-Acting-As: <customer id>` and comes from an officer who covers that customer's zone. Everything
else stays as it is for a customer: the same rules, the same restrictions, the same ledger. What changes:

  * money going in comes out of the OFFICER's wallet (the customer handed her cash), and the officer confirms with HER PIN;
  * the officer attests that the customer is physically present (needed for anything that carries the customer's consent);
  * once the customer has signed in on their own 5 times the officer can no longer act for them, except to pay money in.
"""
from __future__ import annotations

import uuid
from typing import Annotated, Optional

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.coop.errors import CoopError
from app.core.database import get_db
from app.core.dependencies import CurrentUser
from app.models.user import User, UserRole

HEADER = "x-acting-as"
PRESENT_HEADER = "x-customer-present"
SELF_LOGINS_TO_LOCK = 5
# What an officer may still do for a customer who has taken over: read, and pay money in.
LOCKED_POST_OK = ("/coop/contributions",)
# Paying cash in needs no attestation, and the text-alert switch has its own "the customer agreed to the fee" box.
# Everything else an officer does for a customer (joining, withdrawing, loans, guaranteeing, bank) needs her to confirm the customer is with her.
NO_PRESENCE_NEEDED = ("/coop/contributions", "/coop/sms")


def is_locked(user: User) -> bool:
    return user.officer_edit_locked_at is not None


def can_manage(officer: User, target: User | None) -> bool:
    """An officer covers a customer of her zone if she registered them (cash customers) or was added to help them with the cooperative."""
    return bool(target is not None and target.role == UserRole.CUSTOMER and target.deleted_at is None
                and officer.zone_id is not None and target.zone_id == officer.zone_id
                and (target.is_manual_customer or target.coop_officer_id == officer.id))


def has_own_account(target: User) -> bool:
    """A customer who signed up on their own: they run their own app, so some things (loans, guarantees, details, NIN) stay with them."""
    return not target.is_manual_customer


async def managed_customer(db: AsyncSession, officer: User, customer_id) -> User:
    """The customer, if the officer covers them. Otherwise a plain 404."""
    try:
        cid = uuid.UUID(str(customer_id))
    except (ValueError, AttributeError):
        raise CoopError("Customer not found", 404)
    target = await db.get(User, cid)
    if not can_manage(officer, target):
        raise CoopError("Customer not found in your list. If they signed up on their own, add them from \"Not in your list\".", 404)
    return target


def own_account_blocked(path: str, method: str) -> bool:
    """Loans and guarantees need the customer's own consent and signature, so for a customer with their own account they happen in their app."""
    if method == "GET":
        return False
    return (("/coop/loans" in path and not path.endswith("/repay")) or "/coop/invites" in path or path.endswith("/coop/pool"))


async def coop_user(request: Request, current_user: CurrentUser, db: AsyncSession = Depends(get_db)) -> User:
    """The person the cooperative request is about: the signed-in user, or the customer an officer is standing in for."""
    request.state.coop_officer = None
    raw = request.headers.get(HEADER)
    if not raw:
        return current_user
    if current_user.role != UserRole.OFFICER:
        raise CoopError("Only an officer can act for a customer", 403, "not_officer")
    target = await managed_customer(db, current_user, raw)
    if is_locked(target) and not (request.method == "GET" or any(request.url.path.endswith(p) for p in LOCKED_POST_OK)):
        raise CoopError("This customer now signs in on their own, so they manage their own cooperative. You can still pay money in for them.", 403, "customer_took_over")
    if request.method != "GET" and not any(request.url.path.endswith(p) for p in NO_PRESENCE_NEEDED) \
            and request.headers.get(PRESENT_HEADER, "").lower() not in ("1", "yes", "true"):
        raise CoopError("Confirm that the customer is with you before going on.", 400, "customer_not_present")
    if has_own_account(target) and own_account_blocked(request.url.path, request.method):
        raise CoopError("This customer has their own app account, so loans and guarantees are done by them in their own app.", 403, "customer_own_account")
    request.state.coop_officer = current_user
    return target


async def acting_officer(request: Request, _user: User = Depends(coop_user)) -> Optional[User]:
    return getattr(request.state, "coop_officer", None)


CoopUser = Annotated[User, Depends(coop_user)]
ActingOfficer = Annotated[Optional[User], Depends(acting_officer)]

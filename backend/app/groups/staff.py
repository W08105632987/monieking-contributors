"""Who may do what on the MonieKing side. System roles stay as they are; finance duties are granted per person."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups.errors import GroupError
from app.groups.models import MgStaffRole
from app.models.user import User

STAFF_ROLES = ("finance_officer", "finance_supervisor", "accountant", "risk_officer")
STAFF_SYSTEM_ROLES = {"officer", "director", "admin", "service_worker"}


def role_of(user) -> str:
    r = user.role
    return str(r.value if hasattr(r, "value") else r)


def is_director(user) -> bool:
    return role_of(user) == "director"


def is_staff_user(user) -> bool:
    """MonieKing staff may join groups as ordinary members but never hold a financial role in one."""
    return role_of(user) in STAFF_SYSTEM_ROLES


async def staff_roles(db: AsyncSession, user_id) -> set[str]:
    return {r for (r,) in (await db.execute(select(MgStaffRole.role).where(MgStaffRole.user_id == user_id))).all()}


async def has_any(db: AsyncSession, user, roles: set[str], *, directors_ok: bool = True) -> bool:
    if directors_ok and is_director(user):
        return True
    return bool(await staff_roles(db, user.id) & roles)


async def require_any(db: AsyncSession, user, roles: set[str], what: str, *, directors_ok: bool = True) -> None:
    if not await has_any(db, user, roles, directors_ok=directors_ok):
        raise GroupError(f"You are not authorised to {what}", 403, "not_authorised")


async def grant(db: AsyncSession, actor: User, target_id, role: str) -> None:
    if role not in STAFF_ROLES:
        raise GroupError("Unknown finance role")
    target = await db.get(User, target_id)
    if target is None or role_of(target) not in ("director", "admin"):
        raise GroupError("Finance roles can only be given to a director or admin account", 400, "bad_target")
    if await db.get(MgStaffRole, (target_id, role)) is None:
        db.add(MgStaffRole(user_id=target_id, role=role, granted_by=actor.id))
        await db.flush()


async def revoke(db: AsyncSession, target_id, role: str) -> None:
    row = await db.get(MgStaffRole, (target_id, role))
    if row is not None:
        await db.delete(row)
        await db.flush()

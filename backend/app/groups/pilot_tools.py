"""Practice tools for the Groups pilot: move the clock forward and clear the practice data. Test money only.

Every tool first checks that NOTHING real is involved: real money switched off, and not one group, payment, withdrawal or ledger line
that is marked as real. If anything real exists the tool refuses, so it can never touch a customer's money. The clear tool leaves the
rules, their change history, staff roles, the pilot tester list and people's SMS choices alone; it removes the groups and everything
that belongs to them (members, plans, payments, withdrawals, ledgers, notes, audit lines).
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups import service
from app.groups.errors import GroupError
from app.groups.settings_store import Rules, load_rules, set_setting

log = logging.getLogger(__name__)

CLOCK_KEY = "test_clock_offset_days"
MAX_OFFSET_DAYS = 3650
MAX_STEP_DAYS = 400
KEEP = frozenset({"mg_settings", "mg_setting_changes", "mg_staff_roles", "mg_pilot_users", "mg_sms_prefs"})
NOT_A_REAL_MONEY_SIGNAL = frozenset({"mg_day_closings"})      # its is_test column defaults to false even for practice days
_NAME = re.compile(r"^mg_[a-z0-9_]+$")


def _safe(names) -> list[str]:
    out = sorted(n for n in names if _NAME.match(n))
    return out


async def blockers(db: AsyncSession, rules: Rules) -> list[str]:
    """Reasons the practice tools must not run. An empty list means only test data exists."""
    found: list[str] = []
    if rules.live:
        found.append("Real money is switched on for Groups.")
    tables = (await db.execute(text("SELECT table_name FROM information_schema.columns WHERE table_schema = 'public' "
                                    "AND column_name = 'is_test' AND table_name LIKE 'mg\\_%'"))).scalars().all()
    for t in _safe(tables):
        if t in NOT_A_REAL_MONEY_SIGNAL:
            continue
        n = (await db.execute(text(f'SELECT count(*) FROM "{t}" WHERE NOT is_test'))).scalar_one()   # t passed the mg_ name check above
        if int(n):
            found.append(f"{t} holds {int(n)} real-money row(s).")
    return found


async def status(db: AsyncSession, rules: Rules) -> dict:
    why = await blockers(db, rules)
    offset = 0 if rules.live else int(rules.get(CLOCK_KEY))

    async def count(t: str) -> int:
        return int((await db.execute(text(f'SELECT count(*) FROM "{t}"'))).scalar_one())
    return {"available": not why, "blocked_because": why, "offset_days": offset,
            "practice_date": service.today_utc().isoformat(), "real_date": datetime.now(timezone.utc).date().isoformat(),
            "counts": {"groups": await count("mg_groups"), "members": await count("mg_members"), "payments": await count("mg_payments"),
                       "withdrawals": await count("mg_withdrawals")}}


async def advance(db: AsyncSession, rules: Rules, director_id: uuid.UUID, days: int) -> dict:
    """Move the practice clock forward, then run the daily job for the new date (amounts fall due, late marks, reminders, automatic payments)."""
    if not 1 <= int(days) <= MAX_STEP_DAYS:
        raise GroupError(f"Move between 1 and {MAX_STEP_DAYS} days at a time")
    why = await blockers(db, rules)
    if why:
        raise GroupError("Time travel is switched off because real money is involved: " + " ".join(why), 403, "live")
    new = int(rules.get(CLOCK_KEY)) + int(days)
    if new > MAX_OFFSET_DAYS:
        raise GroupError("The practice clock is already very far ahead. Clear the practice data to start again.")
    await set_setting(db, CLOCK_KEY, str(new), director_id, f"Pilot practice: moved the clock forward {int(days)} day(s)")
    rules = await load_rules(db)                      # refreshes the clock the rest of this request reads
    from app.groups import admin
    jobs = await admin.run_daily(db, rules)
    log.warning("groups pilot clock moved +%s day(s) (total %s) by %s", days, new, director_id)
    return {"offset_days": new, "practice_date": service.today_utc().isoformat(), "jobs": jobs}


async def reset(db: AsyncSession, rules: Rules, director_id: uuid.UUID, confirm: str) -> dict:
    """Remove every practice group and everything under it, and put the practice clock back to today."""
    if (confirm or "").strip() != "RESET":
        raise GroupError("Type RESET to confirm")
    why = await blockers(db, rules)
    if why:
        raise GroupError("Clearing is blocked because real money is involved: " + " ".join(why), 403, "live")
    tables = _safe((await db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'mg\\_%'"))).scalars().all())
    doomed = [t for t in tables if t not in KEEP]
    if not doomed:
        raise GroupError("Nothing to clear")
    before = int((await db.execute(text("SELECT count(*) FROM mg_groups"))).scalar_one())
    try:
        # No CASCADE on purpose: if any table outside the Groups set pointed at these, the database refuses and nothing is deleted.
        await db.execute(text("TRUNCATE TABLE " + ", ".join(f'"{t}"' for t in doomed) + " RESTART IDENTITY"))
    except Exception as e:
        raise GroupError("The clear was stopped and nothing was deleted: " + type(e).__name__, 409, "reset_blocked")
    if int(rules.get(CLOCK_KEY)):
        await set_setting(db, CLOCK_KEY, "0", director_id, "Pilot reset: practice clock back to today")
    service.set_clock_offset(0)
    log.warning("groups pilot data cleared by %s (%s group(s), %s table(s))", director_id, before, len(doomed))
    return {"ok": True, "groups_removed": before, "tables_cleared": len(doomed)}

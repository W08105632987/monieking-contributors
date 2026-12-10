"""The company's official year: the day it ends and the day the next one begins.

Anything a director schedules "for next year" (today that is the Food Card daily rate) takes effect on the next
year-start date, not on a fixed 1 January. The year-start defaults to the day after the year-end, and a director can set
it to something else. The cooperative keeps its OWN year-end (coop settings); nothing here touches it.

Both dates are recurring month-and-day values stored as "MM-DD" text in system_config. Until a director sets them the
year is 31 December to 1 January, which is what the app always did, so nothing changes until someone changes it.
"""
import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.settings import PendingRateChange, PendingRateChangeStatus
from app.services.settings_service import get_config_value, set_config_value
from app.utils.audit import log_action

KEY_END = "company_year_end"        # "MM-DD": the last day of the company year
KEY_START = "company_year_start"    # "MM-DD", or "" meaning "the day after the year-end"
DEFAULT_END = "12-31"

_MD = re.compile(r"^(\d{2})-(\d{2})$")
_REF_YEAR = 2023                    # not a leap year, so every month-day that is valid here exists every year

MonthDay = tuple[int, int]


class CompanyYearError(ValueError):
    """A date the director typed cannot be used. The message is safe to show them."""


def parse_md(text: str | None) -> MonthDay:
    m = _MD.match((text or "").strip())
    if not m:
        raise CompanyYearError("Use a month and day, for example 12-31.")
    month, day = int(m.group(1)), int(m.group(2))
    try:
        date(_REF_YEAR, month, day)
    except ValueError:
        raise CompanyYearError("That day does not exist in that month. 29 February cannot be used: choose 28 February or 1 March.")
    return month, day


def fmt_md(md: MonthDay) -> str:
    return f"{md[0]:02d}-{md[1]:02d}"


def day_after(md: MonthDay) -> MonthDay:
    d = date(_REF_YEAR, md[0], md[1]) + timedelta(days=1)
    return d.month, d.day


def on_year(year: int, md: MonthDay) -> date:
    return date(year, md[0], min(md[1], calendar.monthrange(year, md[0])[1]))


MIN_NOTICE_DAYS = 2   # customers are told the day before; the change is applied just after midnight, so it needs 2 clear days


def next_year_start(today: date, start: MonthDay, min_notice_days: int = MIN_NOTICE_DAYS) -> date:
    """The first year-start date that is at least `min_notice_days` away.

    The notice rule matters: customers are notified the day before a change at 06:00 and the change is applied at 00:05,
    so a change dated tomorrow, scheduled after that morning's run, would be applied without anyone being told. Asking on
    the start day itself gives next year's, so a change made on the first day of a year waits a full year."""
    earliest = today + timedelta(days=min_notice_days)
    this_year = on_year(earliest.year, start)
    return this_year if this_year >= earliest else on_year(earliest.year + 1, start)


@dataclass(frozen=True)
class CompanyYear:
    end: MonthDay
    start: MonthDay
    start_is_auto: bool      # True while the start simply follows the day after the year-end


async def load(db: AsyncSession) -> CompanyYear:
    try:
        end = parse_md(await get_config_value(db, KEY_END, DEFAULT_END))
    except CompanyYearError:
        end = parse_md(DEFAULT_END)
    raw_start = (await get_config_value(db, KEY_START, "") or "").strip()
    if raw_start:
        try:
            return CompanyYear(end, parse_md(raw_start), False)
        except CompanyYearError:
            pass
    return CompanyYear(end, day_after(end), True)


async def next_effective_date(db: AsyncSession, today: date) -> date:
    """When a change that must wait for "next year" takes effect, if it is scheduled today."""
    return next_year_start(today, (await load(db)).start)


async def save(db: AsyncSession, *, year_end: str, year_start: str | None, actor_id: UUID) -> CompanyYear:
    """Store the company year. A blank year_start means "the day after the year-end, and keep following it"."""
    end = parse_md(year_end)
    start_text = "" if not (year_start or "").strip() else fmt_md(parse_md(year_start))
    await set_config_value(db, key=KEY_END, value=fmt_md(end), updated_by=actor_id)
    await set_config_value(db, key=KEY_START, value=start_text, updated_by=actor_id)
    return CompanyYear(end, parse_md(start_text) if start_text else day_after(end), not start_text)


async def redate_scheduled(db: AsyncSession, *, today: date, start: MonthDay, actor_id: UUID) -> dict:
    """Move every change that is waiting for next year to the new year-start date.

    A change customers were already told about (notified_at is set) keeps the date they were told: telling people
    one date and applying another is worse than a date that is a little off. Those are reported back, not moved."""
    new_date = next_year_start(today, start)
    rows = (await db.execute(select(PendingRateChange).where(PendingRateChange.status == PendingRateChangeStatus.SCHEDULED))).scalars().all()
    moved, kept = [], []
    for c in rows:
        if c.notified_at is not None:
            kept.append({"id": str(c.id), "setting_key": c.setting_key, "effective_date": c.effective_date.isoformat()})
            continue
        if c.effective_date != new_date:
            old = c.effective_date
            c.effective_date = new_date
            await db.flush()
            await log_action(db, actor_id=actor_id, action="rate_change.redated", entity_type="pending_rate_change", entity_id=str(c.id),
                             old_value={"effective_date": old.isoformat()}, new_value={"effective_date": new_date.isoformat()})
            moved.append({"id": str(c.id), "setting_key": c.setting_key, "from": old.isoformat(), "to": new_date.isoformat()})
    return {"moved": moved, "kept_because_customers_were_told": kept}

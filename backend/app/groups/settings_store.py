"""Loads and changes the Groups rules. One small query per request; every change is recorded with its reason."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.groups.defs import BY_KEY, DEFS, SettingError, parse, typed
from app.groups.models import MgSetting, MgSettingChange


HIDDEN_KEYS = ("test_clock_offset_days",)      # moved only through the Pilot tools, which check that no real money is involved


class Rules:
    def __init__(self, stored: dict[str, str]):
        self._stored = stored

    def get(self, key: str) -> Any:
        d = BY_KEY[key]
        return typed(d, self._stored.get(key, d.default))

    def raw(self, key: str) -> str:
        return self._stored.get(key, BY_KEY[key].default)

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    @property
    def live(self) -> bool:
        return bool(self.get("live_funds"))

    def daily_limit_active(self, on: date | None = None) -> bool:
        eff = self.raw("daily_limit_effective_on")
        if not eff:
            return True
        return (on or date.today()) >= date.fromisoformat(eff)

    def exception_roles(self) -> set[str]:
        return {r.strip() for r in str(self.get("exception_approver_roles")).split(",") if r.strip()}


async def load_rules(db: AsyncSession) -> Rules:
    rows = (await db.execute(select(MgSetting.key, MgSetting.value))).all()
    rules = Rules({k: v for k, v in rows})
    # The practice clock only ever applies to test money. With real money on, Groups runs on the real calendar.
    from app.groups import service
    service.set_clock_offset(0 if rules.live else int(rules.get("test_clock_offset_days")))
    return rules


async def set_setting(db: AsyncSession, key: str, value: Any, actor_id: uuid.UUID, reason: str,
                      effective_on: Optional[date] = None) -> dict:
    if key not in BY_KEY:
        raise SettingError("Unknown setting")
    if not (reason or "").strip():
        raise SettingError("Give a reason for the change")
    new = parse(BY_KEY[key], value)
    row = await db.get(MgSetting, key)
    old = row.value if row else BY_KEY[key].default
    if row:
        row.value, row.updated_by, row.updated_at = new, actor_id, datetime.now(timezone.utc)
    else:
        db.add(MgSetting(key=key, value=new, updated_by=actor_id))
    if old != new:
        db.add(MgSettingChange(key=key, old_value=old, new_value=new, reason=reason.strip(), effective_on=effective_on, changed_by=actor_id))
    await db.flush()
    return {"key": key, "old": old, "new": new}


async def describe(db: AsyncSession) -> list[dict]:
    rules = await load_rules(db)
    return [{"key": d.key, "section": d.section, "label": d.label, "kind": d.kind, "what": d.what, "choices": list(d.choices),
             "min": d.min, "max": d.max, "default": d.default, "value": rules.raw(d.key)} for d in DEFS if d.key not in HIDDEN_KEYS]

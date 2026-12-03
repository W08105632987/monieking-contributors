"""The Groups practice tools: they must refuse when anything real exists, only ever clear Groups tables, and keep the rules and tester list."""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")
from app.groups import pilot_tools, service  # noqa: E402
from app.groups.errors import GroupError  # noqa: E402


class FakeResult:
    def __init__(self, rows): self.rows = rows
    def scalars(self): return SimpleNamespace(all=lambda: list(self.rows))
    def scalar_one(self): return self.rows[0]


class FakeDb:
    """Answers the few catalogue questions the tools ask. `real_rows` is how many real-money rows the database pretends to hold."""
    def __init__(self, real_rows=0, tables=("mg_groups", "mg_members", "mg_payments", "mg_settings", "mg_setting_changes", "mg_pilot_users", "mg_staff_roles", "mg_sms_prefs", "mg_audit")):
        self.real_rows, self.tables, self.sql = real_rows, tables, []

    async def execute(self, stmt):
        s = str(stmt)
        self.sql.append(s)
        if "information_schema.columns" in s:
            return FakeResult(["mg_payments"])
        if "NOT is_test" in s:
            return FakeResult([self.real_rows])
        if "pg_tables" in s:
            return FakeResult(list(self.tables))
        return FakeResult([0])

    async def flush(self): pass


class FakeRules:
    def __init__(self, live=False, offset=0): self.live, self.offset = live, offset
    def get(self, key): return self.offset


def run(coro): return asyncio.run(coro)


def test_blocked_when_real_money_is_on():
    why = run(pilot_tools.blockers(FakeDb(), FakeRules(live=True)))
    assert why and "Real money" in why[0]


def test_blocked_when_a_real_row_exists():
    assert run(pilot_tools.blockers(FakeDb(real_rows=3), FakeRules()))


def test_clear_when_only_test_data():
    assert run(pilot_tools.blockers(FakeDb(), FakeRules())) == []


def test_reset_needs_the_word_and_a_clean_slate():
    with pytest.raises(GroupError):
        run(pilot_tools.reset(FakeDb(), FakeRules(), uuid.uuid4(), "yes"))
    with pytest.raises(GroupError) as e:
        run(pilot_tools.reset(FakeDb(real_rows=1), FakeRules(), uuid.uuid4(), "RESET"))
    assert e.value.status == 403


def test_reset_never_touches_rules_history_staff_pilot_list_or_sms_choices():
    db = FakeDb()
    out = run(pilot_tools.reset(db, FakeRules(), uuid.uuid4(), "RESET"))
    truncate = next(s for s in db.sql if s.startswith("TRUNCATE"))
    for keep in pilot_tools.KEEP:
        assert f'"{keep}"' not in truncate
    assert '"mg_groups"' in truncate and '"mg_audit"' in truncate and "CASCADE" not in truncate
    assert out["ok"] is True


def test_time_travel_refuses_when_real_money_is_involved_and_checks_the_step():
    with pytest.raises(GroupError) as e:
        run(pilot_tools.advance(FakeDb(real_rows=2), FakeRules(), uuid.uuid4(), 5))
    assert e.value.status == 403
    with pytest.raises(GroupError):
        run(pilot_tools.advance(FakeDb(), FakeRules(), uuid.uuid4(), 0))
    with pytest.raises(GroupError):
        run(pilot_tools.advance(FakeDb(), FakeRules(), uuid.uuid4(), pilot_tools.MAX_STEP_DAYS + 1))


def test_practice_clock_moves_today_and_zero_restores_it():
    try:
        service.set_clock_offset(10)
        assert service.today_utc() == (datetime.now(timezone.utc) + timedelta(days=10)).date()
    finally:
        service.set_clock_offset(0)
    assert service.today_utc() == datetime.now(timezone.utc).date()

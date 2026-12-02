"""Who is shown MonieKing Groups: nobody when off, pilot testers (and people already in a group) while in pilot, everyone once live."""
import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("sqlalchemy")
from app.groups import service  # noqa: E402


class FakeRules:
    def __init__(self, **v): self.v = v
    def get(self, k): return self.v[k]


class FakeDb:
    def __init__(self, pilot=False, memberships=0): self.pilot, self.memberships = pilot, memberships
    async def get(self, model, key): return object() if self.pilot else None
    async def execute(self, q): return SimpleNamespace(scalar_one=lambda: self.memberships)


def run(rules, db):
    return asyncio.run(service.has_access(db, FakeRules(**rules), SimpleNamespace(id="u1")))


def test_off_means_nobody():
    assert run({"groups_enabled": False, "pilot_only": False}, FakeDb(pilot=True)) is False


def test_pilot_mode_shows_only_testers_and_existing_members():
    on = {"groups_enabled": True, "pilot_only": True}
    assert run(on, FakeDb()) is False
    assert run(on, FakeDb(pilot=True)) is True
    assert run(on, FakeDb(memberships=1)) is True


def test_live_shows_everyone():
    assert run({"groups_enabled": True, "pilot_only": False}, FakeDb()) is True

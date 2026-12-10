"""GET /users/me is what the app calls on every page load to learn which set-up steps are finished.

It used to answer from the 30-second user cache. A request that read the row just before the PIN was set could write
the old row back into the cache after set-pin cleared it, so /me said "no PIN yet" and the set-up banner came back
on refresh. /me now reads the row itself, so a stale cache entry can never reach the person."""
import asyncio
import os
import uuid

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://x@localhost/x_test")

from app.api.v1.routes import users as users_routes
from app.core.dependencies import _deserialize_user, _serialize_user
from app.models.user import User, UserRole, UserStatus


class _FakeDb:
    def __init__(self, row):
        self.row = row
        self.asked = []

    async def get(self, model, key):
        self.asked.append((model, key))
        return self.row


def _row(**kw):
    return User(id=uuid.uuid4(), role=UserRole.CUSTOMER, full_name="C", phone_number="08000000001", status=UserStatus.ACTIVE, **kw)


def test_me_reports_the_database_row_not_the_stale_cached_copy(monkeypatch):
    # The row in the database: PIN and withdrawal password are both set.
    row = _row(payment_pin_hash="x", withdrawal_password_hash="y")
    # The copy the cache is still holding from before they were set.
    stale = _deserialize_user(_serialize_user(_row()))
    stale.id = row.id
    assert stale.has_payment_pin is False and stale.has_withdrawal_password is False

    seen = {}

    async def fake_build(db, user):
        seen["user"] = user
        return user

    cleared = []

    async def fake_invalidate(user_id):
        cleared.append(user_id)

    monkeypatch.setattr(users_routes, "build_user_response", fake_build)
    monkeypatch.setattr(users_routes, "invalidate_user_cache", fake_invalidate)

    db = _FakeDb(row)
    asyncio.run(users_routes.get_my_profile(stale, db))

    assert seen["user"] is row, "/me must build its answer from the database row"
    assert seen["user"].has_payment_pin is True and seen["user"].has_withdrawal_password is True
    assert db.asked and db.asked[0][1] == stale.id
    assert cleared == [str(stale.id)], "the stale cache entry is dropped so the next request rebuilds it"


def test_me_falls_back_to_the_caller_when_the_row_is_gone(monkeypatch):
    stale = _deserialize_user(_serialize_user(_row()))
    seen = {}

    async def fake_build(db, user):
        seen["user"] = user
        return user

    monkeypatch.setattr(users_routes, "build_user_response", fake_build)
    asyncio.run(users_routes.get_my_profile(stale, _FakeDb(None)))
    assert seen["user"] is stale

"""Runs the people / activity / alert-evidence queries on a REAL Postgres (they use Postgres-only SQL).
Set TEST_DATABASE_URL=postgresql+asyncpg://... (an empty throwaway database) to run it; skipped otherwise.
It DROPS and recreates the public schema of that database, so never point it at anything you care about."""
import os
import uuid
from datetime import datetime, timezone

import pytest

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="needs TEST_DATABASE_URL (a throwaway Postgres)")


@pytest.mark.asyncio
async def test_people_and_activity_merge_anonymous_session_into_the_person():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    import app.main  # noqa: F401  (imports every model)
    from app.core.database import Base
    from app.models.access_event import AccessEvent
    from app.models.analytics_event import AnalyticsEvent
    from app.models.user import User, UserRole
    from app.services import activity_service as A

    eng = create_async_engine(URL)
    async with eng.begin() as c:
        await c.execute(text("drop schema public cascade")); await c.execute(text("create schema public"))
        for seq in ("customer_number_seq", "coop_card_seq", "card_number_seq"):
            await c.execute(text(f"create sequence {seq}"))
        await c.run_sync(Base.metadata.create_all)
    S = async_sessionmaker(eng, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    async with S() as db:
        u = User(id=uuid.uuid4(), full_name="Ada Obi", phone_number="08011112222", role=UserRole.CUSTOMER)
        db.add(u); await db.flush()
        db.add_all([
            AccessEvent(at=now, user_id=None, visitor_key="vk1", session_id="s1", ip="1.1.1.1", user_agent="UA", method="POST", route="/api/v1/auth/login", status=401, kind="login"),
            AccessEvent(at=now, user_id=u.id, visitor_key="vk1", session_id="s1", ip="1.1.1.1", user_agent="UA", method="POST", route="/api/v1/auth/login", status=200, kind="login"),
            AccessEvent(at=now, user_id=None, visitor_key="vk2", ip="9.9.9.9", user_agent="python-requests", method="POST", route="/api/v1/wallets/fund", status=403, kind="action"),
            AnalyticsEvent(session_id="s1", user_id=u.id, event_type="pageview", path="/customer/airtime-data"),
        ])
        await db.commit()
        p = await A.people(db, "today")
        assert p["total"] == 2 and p["signed_in"] == 1 and p["visitors"] == 1
        ada = next(x for x in p["people"] if x["registered"])
        assert (ada["logins_ok"], ada["logins_failed"], ada["pages"]) == (1, 1, 1)       # the anonymous session was folded into her
        script = next(x for x in p["people"] if not x["registered"])
        assert script["flag"] == "server activity but never opened the app"
        act = await A.activity(db, f"u:{u.id}", "7d")
        assert any(i["title"] == "Looked, but bought nothing" for i in act["insights"])

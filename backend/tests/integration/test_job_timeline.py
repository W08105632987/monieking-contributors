"""Service Worker Command: the jobs list (awaiting-provider filter, day order) and the per-job progress view."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from tests.integration import groups_world as GW

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")


def run(coro):
    return asyncio.run(coro)


def test_timeline_and_list():
    async def go():
        import httpx
        from fastapi import Header
        from sqlalchemy import select
        import app.main as main_mod
        from app.core.dependencies import get_current_user
        from app.models.job_pool_event import JobPoolEvent
        from app.models.manual_service_request import ManualServiceRequest, ManualServiceStatus
        from app.models.user import User, UserRole

        w = await GW.build()
        cust = w.users["ada"]
        worker = User(role=UserRole.SERVICE_WORKER, full_name="Chidi Worker", phone_number="08099990001", worker_type="affiliated")
        w.db.add(worker); await w.db.flush()
        now = datetime.now(timezone.utc)
        H = lambda h: now - timedelta(hours=h)

        def mk(status, created, **kw):
            j = ManualServiceRequest(user_id=cust.id, service_category="nin_modification", service_type="", price_kobo=1_000_000, consent_given=True, status=status, created_at=created, **kw)
            w.db.add(j); return j
        pending = mk(ManualServiceStatus.PENDING, H(1))
        working = mk(ManualServiceStatus.PROCESSING, H(3), claimed_by_id=worker.id, claimed_at=H(2.5))
        waiting = mk(ManualServiceStatus.AWAITING_PROVIDER, H(30), claimed_by_id=worker.id, claimed_at=H(29))
        done = mk(ManualServiceStatus.SUCCESSFUL, H(52), claimed_by_id=worker.id, claimed_at=H(51), completed_at=H(48), worker_type="affiliated", worker_commission_kobo=300_000)
        await w.db.flush()
        w.db.add_all([JobPoolEvent(job_id=waiting.id, event_type="claimed", actor_id=worker.id, created_at=H(29)),
                      JobPoolEvent(job_id=waiting.id, event_type="sent_to_provider", actor_id=worker.id, created_at=H(28)),
                      JobPoolEvent(job_id=done.id, event_type="claimed", actor_id=worker.id, created_at=H(51)),
                      JobPoolEvent(job_id=done.id, event_type="sent_to_provider", actor_id=worker.id, created_at=H(50)),
                      JobPoolEvent(job_id=done.id, event_type="resolved", actor_id=worker.id, created_at=H(48))])
        await w.db.commit()

        async def who(x_test_user: str = Header(...)):
            async with w.maker() as s:
                return (await s.execute(select(User).where(User.id == w.users[x_test_user].id))).scalar_one()
        main_mod.app.dependency_overrides[get_current_user] = who
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=main_mod.app), base_url="http://t")
        D = {"x-test-user": "dir1"}

        # only directors
        assert (await c.get("/api/v1/worker/jobs/all", headers={"x-test-user": "ada"})).status_code == 403
        assert (await c.get(f"/api/v1/worker/jobs/{pending.id}/timeline", headers={"x-test-user": "ada"})).status_code == 403

        # the awaiting-provider filter returns exactly the parked job, with the day it was handed over
        r = (await c.get("/api/v1/worker/jobs/all", params={"job_status": "awaiting_provider"}, headers=D)).json()
        assert [j["id"] for j in r["data"]] == [str(waiting.id)] and r["data"][0]["stage"] == "awaiting_provider"
        assert abs((datetime.fromisoformat(r["data"][0]["stage_since"]) - H(28)).total_seconds()) < 5

        # newest first by the day each job was DONE (open jobs by the day they started)
        r = (await c.get("/api/v1/worker/jobs/all", params={"page_size": 200}, headers=D)).json()
        assert r["page_size"] == 50
        assert [j["id"] for j in r["data"]] == [str(x.id) for x in (pending, working, waiting, done)]
        fin = [j for j in r["data"] if j["id"] == str(done.id)][0]
        assert fin["stage"] == "completed" and fin["took_seconds"] == 4 * 3600

        # the progress view: a job still waiting on the provider
        t = (await c.get(f"/api/v1/worker/jobs/{waiting.id}/timeline", headers=D)).json()
        assert t["stage"] == "awaiting_provider" and t["took_seconds"] is None and t["open_seconds"] >= 30 * 3600 - 5
        assert [s["key"] for s in t["steps"]] == ["initiated", "claimed", "awaiting_provider", "outcome"]
        assert [s["state"] for s in t["steps"]] == ["done", "done", "current", "upcoming"]
        assert t["steps"][1]["label"] == "Picked up by Chidi Worker" and t["job"]["worker_type"] == "affiliated"

        # a job nobody has picked up yet
        t = (await c.get(f"/api/v1/worker/jobs/{pending.id}/timeline", headers=D)).json()
        assert t["stage"] == "pending" and [s["state"] for s in t["steps"]] == ["current", "upcoming"]

        # a finished job: every step done, total time shown, time spent in each stage
        t = (await c.get(f"/api/v1/worker/jobs/{done.id}/timeline", headers=D)).json()
        assert t["stage"] == "completed" and t["took_seconds"] == 4 * 3600 and t["open_seconds"] is None
        assert [s["key"] for s in t["steps"]] == ["initiated", "claimed", "awaiting_provider", "completed"] and all(s["state"] == "done" for s in t["steps"])
        assert [s["seconds_in_step"] for s in t["steps"]] == [3600, 3600, 2 * 3600, None]
        assert [e["type"] for e in t["events"]] == ["claimed", "sent_to_provider", "resolved"]
        assert (await c.get("/api/v1/worker/jobs/00000000-0000-0000-0000-000000000000/timeline", headers=D)).status_code == 404
        main_mod.app.dependency_overrides.pop(get_current_user, None)
        await c.aclose()
    run(go())

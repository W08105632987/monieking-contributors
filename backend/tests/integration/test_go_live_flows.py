"""Go-live checks that need no live data: they build their own throwaway database (like the other integration tests).

Covers: the Groups claim step after approval (incl. the bank-short guard), group reminders, the commission-to-wallet move,
and buying services as an officer or service worker (KYC gate, zone rule, new-worker rule).
Run:  TEST_DATABASE_URL=postgresql+asyncpg://.../monieking_test pytest tests/integration/test_go_live_flows.py
"""
import asyncio
import os
import uuid
from datetime import datetime, timezone

import pytest

from tests.integration import groups_world as GW

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")


def run(coro):
    return asyncio.run(coro)


async def _client(w):
    import httpx
    from fastapi import Header
    from sqlalchemy import select
    import app.main as main_mod
    from app.core.dependencies import get_current_user
    from app.models.user import User

    async def who(x_test_user: str = Header(...)):
        async with w.maker() as s:
            return (await s.execute(select(User).where(User.id == w.users[x_test_user].id))).scalar_one()
    main_mod.app.dependency_overrides[get_current_user] = who
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main_mod.app), base_url="http://t")


async def _approved_withdrawal(w, g, amount=200_000):
    """request -> group approves -> a director approves, exactly as in the app. Returns the approved withdrawal."""
    from app.groups import beneficiaries, payments, withdrawals as W
    r = await GW.rules(w)
    await GW.setting(w, "first_withdrawal_wait_days", "0")
    await GW.setting(w, "beneficiary_wait_hours", "0")
    for k in ["ada", "bola", "chike", "dayo", "eze"]:
        await payments.contribute(w.db, await GW.rules(w), w.users[k], g.id, 500_000)
    r = await GW.rules(w)
    b = await beneficiaries.submit(w.db, r, w.users["ada"], g, {"kind": "group_account", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"}, resolver=GW.resolver("OBI FAMILY FUND"))
    await beneficiaries.review(w.db, r, w.users["fin1"], b, True, "documents seen")
    return r, b


def test_claim_after_approval_in_a_real_group_gives_a_clear_answer_and_works_once_the_bank_is_funded():
    async def go():
        from app.groups import withdrawals as W
        from app.groups.errors import GroupError
        w = await GW.build()
        g = await GW.make_live_group(w)
        r, ben = await _approved_withdrawal(w, g)
        g.is_test = False                                   # this group now handles real money
        await w.db.flush()
        wd = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=200_000, purpose="Roof", beneficiary_id=ben.id)
        await W.group_decide(w.db, r, w.users["bola"], wd["id"], True)
        out = await W.group_decide(w.db, r, w.users["chike"], wd["id"], True)
        for d in ("dir1", "dir2", "dir3"):
            if out["status"] == "approved":
                break
            out = await W.director_decide(w.db, r, w.users[d], wd["id"], True)
        assert out["status"] == "approved", out["status"]
        # no money has been moved to the Cooperative bank yet: the claim is refused, with a message that says exactly why
        with pytest.raises(GroupError) as e:
            await W.claim(w.db, r, w.users["dir1"], wd["id"])
        assert e.value.code == "bank_short" and "Move money from Monnify" in str(e.value)
        # management can switch that guard off; then the very same claim works
        await GW.setting(w, "block_claim_if_bank_short", "false")
        r = await GW.rules(w)
        assert (await W.claim(w.db, r, w.users["dir1"], wd["id"]))["status"] == "processing"
        with pytest.raises(GroupError) as e2:                # a second director cannot claim it again
            await W.claim(w.db, r, w.users["dir2"], wd["id"])
        assert e2.value.code in ("already_claimed", "bad_state")
        await w.db.commit()
    run(go())


def test_group_reminders_who_can_send_limits_and_channels():
    async def go():
        w = await GW.build()
        g = await GW.make_live_group(w)
        await w.db.commit()
        c = await _client(w)
        U = f"/api/v1/groups/{g.id}/remind"
        h = lambda u: {"x-test-user": u}
        r = await c.post(U, json={"channel": "app"}, headers=h("dayo"))            # an ordinary member
        assert r.status_code == 403, r.text
        r = await c.post(U, json={"channel": "app"}, headers=h("ada"))             # the admin: everyone who has not paid, except themselves
        assert r.status_code == 200 and r.json()["sent"] == 4, r.text
        r = await c.post(U, json={"channel": "email"}, headers=h("ada"))
        assert r.status_code == 200 and r.json()["emailed"] == 0                    # nobody has a verified email in this test
        r = await c.post(U, json={"channel": "both", "user_ids": [str(w.users["dayo"].id)]}, headers=h("bola"))   # an officer, one person
        assert r.status_code == 200 and r.json()["sent"] == 1, r.text
        r = await c.post(U, json={"channel": "bad"}, headers=h("ada"))
        assert r.status_code == 422
        for _ in range(2):
            assert (await c.post(U, json={"channel": "app"}, headers=h("ada"))).status_code == 200
        r = await c.post(U, json={"channel": "app"}, headers=h("ada"))             # the 6th in an hour is refused
        assert r.status_code == 429, r.text
    run(go())


def test_services_for_officers_and_workers_kyc_zone_and_new_worker_rules():
    async def go():
        from sqlalchemy import text
        from app.core.security import hash_withdrawal_password
        from app.models.user import User, UserRole
        from app.models.zone import Zone
        w = await GW.build()
        db = w.db
        z1, z2 = Zone(id=uuid.uuid4(), name="Z1"), Zone(id=uuid.uuid4(), name="Z2")
        db.add_all([z1, z2])
        await db.flush()
        old, new = datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 12, 20, tzinfo=timezone.utc)

        def mk(key, role, phone, nin, zone=None, created=None):
            u = User(role=role, full_name=key, phone_number=phone, nin_linked=nin, zone_id=zone, payment_pin_hash=hash_withdrawal_password("7391"))
            if created:
                u.created_at = created
            return u
        extra = {"officer1": mk("officer1", UserRole.OFFICER, "08011110001", True, z1.id), "cust2": mk("cust2", UserRole.CUSTOMER, "08011110002", True, z2.id),
                 "worker_new": mk("worker_new", UserRole.SERVICE_WORKER, "08011110003", False, None, new),
                 "worker_old": mk("worker_old", UserRole.SERVICE_WORKER, "08011110004", False, None, old),
                 "worker_nin": mk("worker_nin", UserRole.SERVICE_WORKER, "08011110005", True, None, old)}
        for k, u in extra.items():
            db.add(u)
            await db.flush()
            w.users[k] = u
        await db.commit()
        c = await _client(w)
        h = lambda u: {"x-test-user": u}
        pay = {"biller_id": str(uuid.uuid4()), "customer_reference": "08030000000", "amount_kobo": 10_000, "pin": "7391"}

        # buying for yourself needs a verified identity, workers included
        r = await c.post("/api/v1/bill-payments/pay", json=pay, headers=h("worker_old"))
        assert r.status_code == 403 and "kyc_required" in r.text, r.text
        r = await c.post("/api/v1/bill-payments/pay", json=pay, headers=h("worker_nin"))      # verified: gets past the gate (then fails on the made-up biller)
        assert "kyc_required" not in r.text and r.status_code != 403, r.text
        r = await c.post("/api/v1/manual-services", json={"service_category": "nin_modification", "service_type": "update_name", "consent_given": True, "transaction_pin": "7391"}, headers=h("worker_old"))
        assert r.status_code == 403 and "kyc_required" in r.text, r.text
        r = await c.post("/api/v1/verifications/lookups", json={"method": "nin", "fields": {}, "consent": True, "client_request_id": "x1"}, headers=h("worker_old"))
        assert r.status_code == 403 and "kyc_required" in r.text, r.text

        # an officer acting for a customer outside their zone is still refused
        r = await c.post(f"/api/v1/bill-payments/pay?customer_id={w.users['cust2'].id}", json=pay, headers=h("officer1"))
        assert r.status_code == 403, r.text

        # a worker who joined after the cut-off cannot take jobs until verified; an older one is not blocked by KYC
        r = await c.post(f"/api/v1/worker/jobs/{uuid.uuid4()}/claim", headers=h("worker_new"))
        assert r.status_code == 403 and "kyc_required" in r.text, r.text
        r = await c.post(f"/api/v1/worker/jobs/{uuid.uuid4()}/claim", headers=h("worker_old"))
        assert "kyc_required" not in r.text, r.text

        # an officer's own history needs no customer_id; a worker's neither
        for u in ("officer1", "worker_nin"):
            r = await c.get("/api/v1/history", headers=h(u))
            assert r.status_code == 200, (u, r.text)
    run(go())


def test_commission_to_wallet_moves_exactly_what_it_says_and_refuses_too_much(monkeypatch):
    async def go():
        from sqlalchemy import select
        from app.core.security import hash_withdrawal_password
        from app.models.officer_earnings import OfficerPayout
        from app.models.user import User, UserRole
        from app.models.wallet import Wallet
        from app.services import officer_earnings_service as svc
        w = await GW.build()
        o = User(role=UserRole.OFFICER, officer_type="affiliated", full_name="Aff Officer", phone_number="08099990001", nin_linked=True, payment_pin_hash=hash_withdrawal_password("7391"))
        w.db.add(o)
        await w.db.flush()
        w.users["aff"] = o
        await w.db.commit()

        async def fake_balance(db, officer_id):          # the balance maths has its own tests; here we check the move itself
            return {"earned_kobo": 100_000, "paid_out_kobo": 0, "pending_payout_kobo": 0, "available_kobo": 100_000}
        monkeypatch.setattr(svc, "balance", fake_balance)
        c = await _client(w)
        h = {"x-test-user": "aff"}
        r = await c.post("/api/v1/officer-earnings/me/to-wallet", json={"amount_naira": 400, "pin": "7391"}, headers=h)
        assert r.status_code == 200 and r.json()["moved_kobo"] == 40_000, r.text
        r = await c.post("/api/v1/officer-earnings/me/to-wallet", json={"amount_naira": 400, "pin": "1111"}, headers=h)
        assert r.status_code == 403                                                  # wrong PIN moves nothing
        r = await c.post("/api/v1/officer-earnings/me/to-wallet", json={"amount_naira": 5_000, "pin": "7391"}, headers=h)
        assert r.status_code == 400                                                  # more than is available
        async with w.maker() as s:
            wal = (await s.execute(select(Wallet).where(Wallet.owner_id == o.id))).scalar_one()
            assert wal.balance_kobo == 40_000
            rows = (await s.execute(select(OfficerPayout).where(OfficerPayout.officer_id == o.id))).scalars().all()
            assert len(rows) == 1 and rows[0].status == "paid" and rows[0].amount_kobo == 40_000 and rows[0].bank_name == "MonieKing wallet"
    run(go())

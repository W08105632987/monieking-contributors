"""MonieKing Groups through the real HTTP app: who can reach what, error shapes, settings history, idempotent payments, scheduled run."""
import asyncio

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


def test_http_access_errors_settings_and_idempotent_payment():
    async def go():
        w = await GW.build()
        await w.db.commit()
        c = await _client(w)
        P = "/api/v1/groups"
        A = "/api/v1/groups-admin"

        r = await c.get(f"{P}/config", headers={"x-test-user": "ada"})
        assert r.status_code == 200 and r.json()["can_create"] is True and r.json()["withdrawal_fee_bps"] == 100 and r.json()["test_money_only"] is True
        r = await c.get(f"{P}/config", headers={"x-test-user": "noid"})
        assert r.json()["can_create"] is False and "verification" in r.json()["why_not"]

        r = await c.post(P, json={"name": "No ID Club"}, headers={"x-test-user": "noid"})
        assert r.status_code == 403 and r.json()["code"] == "kyc_required" and "detail" in r.json()
        r = await c.post(P, json={"name": "Obi Family Fund", "exit_policy_text": "Fair shares", "category": "family"}, headers={"x-test-user": "ada"})
        assert r.status_code == 200, r.text
        gid = r.json()["id"]
        r = await c.post(P, json={"name": "x"}, headers={"x-test-user": "ada"})
        assert r.status_code == 422                                                     # name too short: validation, not a crash

        # members only
        assert (await c.get(f"{P}/{gid}", headers={"x-test-user": "dayo"})).json()["code"] == "not_member"
        assert (await c.get(f"{P}/{gid}", headers={"x-test-user": "ada"})).status_code == 200
        assert (await c.get(f"{P}/mine", headers={"x-test-user": "ada"})).json()["groups"][0]["my_role"] == "admin"

        # staff area: customers are refused, directors and admins are in
        assert (await c.get(f"{A}/overview", headers={"x-test-user": "ada"})).status_code == 403
        assert (await c.get(f"{A}/overview", headers={"x-test-user": "dir1"})).status_code == 200
        assert (await c.get(f"{A}/queue", headers={"x-test-user": "fin1"})).status_code == 200
        assert (await c.get(f"{A}/me", headers={"x-test-user": "fin2"})).json()["finance_roles"] == ["accountant", "finance_supervisor"]

        # settings: directors only, a reason is compulsory, bad values are refused, and every change is kept
        assert (await c.put(f"{A}/settings/withdrawal_fee_bps", json={"value": "150", "reason": "Board approved 1.5%"}, headers={"x-test-user": "fin1"})).status_code == 403
        r = await c.put(f"{A}/settings/withdrawal_fee_bps", json={"value": "150", "reason": "Board approved 1.5%"}, headers={"x-test-user": "dir1"})
        assert r.status_code == 200 and r.json()["old"] == "100" and r.json()["new"] == "150"
        r = await c.put(f"{A}/settings/withdrawal_fee_bps", json={"value": "abc", "reason": "typo"}, headers={"x-test-user": "dir1"})
        assert r.status_code == 400 and r.json()["code"] == "bad_setting"
        h = (await c.get(f"{A}/settings/withdrawal_fee_bps/history", headers={"x-test-user": "dir2"})).json()["history"]
        assert h[0]["new"] == "150" and h[0]["reason"] == "Board approved 1.5%" and h[0]["by"] == "Director One"
        assert (await c.get(f"{P}/config", headers={"x-test-user": "ada"})).json()["withdrawal_fee_bps"] == 150      # the app follows the setting at once

        # an active group: the same payment key twice pays once
        from app.groups import ledger
        g = await GW.make_live_group(w)
        await w.db.commit()
        body = {"amount_kobo": 500_000}
        a = await c.post(f"{P}/{g.id}/pay", json=body, headers={"x-test-user": "dayo", "idempotency-key": "pay-1"})
        b = await c.post(f"{P}/{g.id}/pay", json=body, headers={"x-test-user": "dayo", "idempotency-key": "pay-1"})
        assert a.status_code == 200 and a.json() == b.json()
        c2 = await c.post(f"{P}/{g.id}/pay", json={"amount_kobo": 900_000}, headers={"x-test-user": "dayo", "idempotency-key": "pay-1"})
        assert c2.status_code == 409 and c2.json()["code"] == "idempotency_key_reused"      # a reused key can never replay a different payment
        assert (await c.get(f"{P}/receipts/{a.json()['reference']}", headers={"x-test-user": "dayo"})).json()["amount_kobo"] == 500_000
        assert (await c.get(f"{P}/receipts/{a.json()['reference']}", headers={"x-test-user": "eze"})).status_code == 404   # a receipt is private
        async with w.maker() as s:
            assert await ledger.balance(s, g.id) == 500_000
        # everyone sees who paid; amounts follow the group's privacy setting (officers only here)
        m = (await c.get(f"{P}/{g.id}/members", headers={"x-test-user": "eze"})).json()["members"]
        dayo = [x for x in m if x["name"] == "Dayo Bello"][0]
        assert dayo["payment_status"] == "paid" and "contributed_kobo" not in dayo
        eze = [x for x in m if x["name"] == "Eze Nwa"][0]
        assert eze["payment_status"] == "not_paid" and "outstanding_kobo" in eze
        assert "contributed_kobo" in [x for x in (await c.get(f"{P}/{g.id}/members", headers={"x-test-user": "ada"})).json()["members"] if x["name"] == "Dayo Bello"][0]
        # a member can always download their own statement; the full ledger is for officers
        assert (await c.get(f"{P}/{g.id}/statement.csv", headers={"x-test-user": "dayo"})).status_code == 200
        assert (await c.get(f"{P}/{g.id}/ledger", headers={"x-test-user": "dayo"})).status_code == 403
        assert (await c.get(f"{P}/{g.id}/ledger.csv", headers={"x-test-user": "ada"})).status_code == 200
        # non-officers cannot touch withdrawals
        r = await c.post(f"{P}/{g.id}/withdrawals", json={"amount_kobo": 100_000, "purpose": "Not allowed", "beneficiary_id": "00000000-0000-0000-0000-000000000000"}, headers={"x-test-user": "dayo"})
        assert r.status_code == 403
        import app.main as main_mod
        from app.core.dependencies import get_current_user
        main_mod.app.dependency_overrides.pop(get_current_user, None)
        await c.aclose()
    run(go())


def test_the_daily_run_reminds_once_pays_automatically_and_expires_subscriptions():
    async def go():
        from datetime import date, timedelta
        from sqlalchemy import func, select, text
        from app.groups import admin, ledger, payments, service
        from app.groups.models import MgAudit, MgSubscription
        from app.models.notification import Notification
        from app.models.wallet import TxCategory
        from app.services.wallet_service import credit_wallet, get_or_create_wallet
        w = await GW.build()
        await GW.setting(w, "live_funds", "true")
        for k in ("ada", "bola", "chike", "dayo", "eze"):
            wal = await get_or_create_wallet(w.db, w.users[k].id)
            await credit_wallet(w.db, wallet=wal, amount_kobo=(100 if k == "eze" else 10_000_000), category=TxCategory.WALLET_FUNDING, reference=f"seed-{k}", description="seed", initiated_by=w.users[k].id)
        g = await GW.make_live_group(w, cycles=3, freq="weekly")
        r = await GW.rules(w)
        for k in ("dayo", "eze"):                                              # two members switch on automatic payment (off by default)
            m = await service.get_member(w.db, g.id, w.users[k].id)
            assert m.auto_pay is False
            await service.set_auto_pay(w.db, r, m, True)
        out = await admin.run_daily(w.db, r)
        assert out["auto_paid"] == 1 and out["auto_failed"] == 1                 # dayo paid; eze's wallet was empty, so nothing was recorded and eze was told
        assert await ledger.balance(w.db, g.id) == 500_000
        n_failed = (await w.db.execute(select(func.count()).select_from(Notification).where(Notification.user_id == w.users["eze"].id, Notification.title.like("Automatic payment did not%")))).scalar_one()
        assert n_failed == 1
        first = out["reminders"]
        again = await admin.run_daily(w.db, r)
        assert again["reminders"] == 0 or again["reminders"] < first or first == 0      # each reminder goes out once, never repeated on a re-run
        rem = (await w.db.execute(select(func.count()).select_from(MgAudit).where(MgAudit.action.like("reminder:%")))).scalar_one()
        assert rem == first
        # an expired subscription just puts the group back on Free: money and records are untouched
        w.db.add(MgSubscription(group_id=g.id, tier="premium", status="active", starts_on=date.today() - timedelta(days=400), ends_on=date.today() - timedelta(days=35), price_kobo=1))
        g.tier = "premium"
        await w.db.flush()
        assert await admin.expire_subscriptions(w.db, date.today()) == 1
        assert g.tier == "free" and await ledger.balance(w.db, g.id) == 500_000
        await w.db.commit()
    run(go())

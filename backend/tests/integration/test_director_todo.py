"""The director's to-do list: it shows what is waiting for THAT director, drops it the moment it is done, and the duty badges list who holds which role."""
import asyncio
from datetime import date

import pytest

from tests.integration import groups_world as GW
from tests.integration.test_groups_flow import _fund_and_pay, _fund_bank, _payout_account

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")


def run(coro):
    return asyncio.run(coro)


def keys(todo):
    return {i["key"]: i["count"] for i in todo["items"]}


def test_todo_follows_a_group_withdrawal_and_badges_show_duties():
    async def go():
        from app.groups import treasury, withdrawals as W
        from app.services import director_todo as T
        w = await GW.build()
        await GW.setting(w, "first_withdrawal_wait_days", "0")
        await GW.setting(w, "split_guard_hours", "0")
        r = await GW.rules(w)
        d1, d2, d3, fin1 = w.users["dir1"], w.users["dir2"], w.users["dir3"], w.users["fin1"]

        t = await T.build(w.db, d1)
        assert "groups_no_finance_officer" not in keys(t)                      # fin1 holds the role in the test world
        assert set(keys(t)) <= {"officers_unclassified"}                      # a fresh system: only the field officer with no type set is waiting

        g = await GW.make_live_group(w)
        await _fund_and_pay(w, g, ["ada", "bola", "chike", "dayo", "eze"])
        s = await treasury.record_sweep(w.db, r, fin1, direction="to_bank", amount_kobo=2_500_000, transfer_date=date.today(), reference="TRF-1", proof_ref="p.pdf")
        assert keys(await T.build(w.db, d1))["groups_sweeps"] == 1             # a director other than the recorder is asked to confirm
        assert "groups_sweeps" not in keys(await T.build(w.db, fin1))          # the person who recorded it is not asked
        await treasury.confirm_sweep(w.db, r, w.users["fin2"], s.id, True)
        assert "groups_sweeps" not in keys(await T.build(w.db, d1))            # done: gone

        ben = await _payout_account(w, g)
        wd = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=1_000_000, purpose="Roof deposit", beneficiary_id=ben.id)
        wid = wd["id"]
        assert "groups_approve" not in keys(await T.build(w.db, d1))           # the group has not approved yet
        await W.group_decide(w.db, r, w.users["bola"], wid, True)
        await W.group_decide(w.db, r, w.users["chike"], wid, True)
        assert keys(await T.build(w.db, d1))["groups_approve"] == 1
        assert keys(await T.build(w.db, d2))["groups_approve"] == 1
        await W.director_decide(w.db, r, d1, wid, True)
        assert "groups_approve" not in keys(await T.build(w.db, d1))           # approved: gone
        for d in (d1, d2, d3):
            assert keys(await T.build(w.db, d))["groups_claim"] == 1           # ready to be claimed by any director
        await W.claim(w.db, r, d2, wid)
        assert "groups_claim" not in keys(await T.build(w.db, d3))             # one owner: it leaves everyone else's list
        assert keys(await T.build(w.db, d2))["groups_record_paid"] == 1        # and moves to the owner's "record the payment"
        assert "groups_record_paid" not in keys(await T.build(w.db, d1))
        await W.mark_paid(w.db, r, d2, wid, bank_reference="T1", payment_details="x", proof_ref="p.pdf", transfer_initiator_id=d1.id, transfer_approver_id=d3.id)
        assert not any(k.startswith("groups_") and k != "groups_no_finance_officer" for k in keys(await T.build(w.db, d2)))

        # a director who belongs to the group is never asked to approve or claim its money
        from app.groups import service
        inv = await service.create_invite(w.db, r, await service.get_member(w.db, g.id, w.users["ada"].id), g, as_link=True, max_uses=5)
        terms = await service.terms_for(w.db, r, g)
        await service.accept_invite(w.db, r, d3, inv["token"], terms["digest"])
        wd2 = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=500_000, purpose="Second need", beneficiary_id=ben.id)
        await W.group_decide(w.db, r, w.users["bola"], wd2["id"], True)
        await W.group_decide(w.db, r, w.users["chike"], wd2["id"], True)
        assert keys(await T.build(w.db, d1))["groups_approve"] == 1
        assert "groups_approve" not in keys(await T.build(w.db, d3))           # d3 is a member of this group: the rule bars d3, so d3 is not asked

        # badges
        out = (await T.duties(w.db))["duties"]
        fin = {x["label"] for x in out[str(w.users["dir1"].id)]}
        assert "Finance Officer" not in fin                                     # fin1 is an admin account, not a director, so no director wears it
        risk = {x["label"] for x in out[str(w.users["risk"].id)]}
        assert risk == {"Risk Officer"}
        assert all(isinstance(v, list) for v in out.values()) and str(d1.id) in out
        await w.db.commit()
    run(go())


def test_http_access_and_one_broken_area_does_not_hide_the_rest():
    async def go():
        import httpx
        from fastapi import Header
        from sqlalchemy import select
        import app.main as main_mod
        from app.core.dependencies import get_current_user
        from app.models.user import User
        w = await GW.build()
        await w.db.commit()

        async def who(x_test_user: str = Header(...)):
            async with w.maker() as s:
                return (await s.execute(select(User).where(User.id == w.users[x_test_user].id))).scalar_one()
        main_mod.app.dependency_overrides[get_current_user] = who
        c = httpx.AsyncClient(transport=httpx.ASGITransport(app=main_mod.app), base_url="http://t")
        assert (await c.get("/api/v1/director-todo", headers={"x-test-user": "ada"})).status_code == 403      # customers are refused
        assert (await c.get("/api/v1/director-todo/duties", headers={"x-test-user": "ada"})).status_code == 403
        r = await c.get("/api/v1/director-todo", headers={"x-test-user": "dir1"})
        assert r.status_code == 200 and set(r.json()) >= {"items", "total", "urgent", "generated_at"}
        assert (await c.get("/api/v1/director-todo/duties", headers={"x-test-user": "dir2"})).status_code == 200

        from sqlalchemy import text
        async with w.maker() as s:                                    # break one area: drop the table the officer-payout question reads
            await s.execute(text("DROP TABLE officer_payouts CASCADE"))
            await s.commit()
        r = await c.get("/api/v1/director-todo", headers={"x-test-user": "dir1"})
        assert r.status_code == 200                                    # the list still loads
        main_mod.app.dependency_overrides.pop(get_current_user, None)
        await c.aclose()
    run(go())

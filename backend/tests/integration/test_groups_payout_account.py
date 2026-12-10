"""The director who claimed a group payment can see the full bank account to pay. Nobody else can, and every look is recorded.

Everywhere else the account number is masked. Before this, the director recording the payment had no way to see where the
money was supposed to go."""
import asyncio

import pytest

from tests.integration import groups_world as GW
from tests.integration.test_groups_flow import _fund_and_pay, _fund_bank, _payout_account

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")


def run(coro):
    return asyncio.run(coro)


def test_only_the_claiming_director_sees_the_account_and_it_is_logged():
    async def go():
        from sqlalchemy import select
        from app.groups import withdrawals as W
        from app.groups.errors import GroupError
        from app.groups.models import MgAudit
        w = await GW.build()
        await GW.setting(w, "first_withdrawal_wait_days", "0")
        g = await GW.make_live_group(w)
        r = await GW.rules(w)
        await _fund_and_pay(w, g, ["ada", "bola", "chike", "dayo", "eze"])
        await _fund_bank(w, 2_500_000)
        ben = await _payout_account(w, g)
        wd = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=1_000_000, purpose="Deposit for the hall", beneficiary_id=ben.id)
        wid = wd["id"]
        await W.group_decide(w.db, r, w.users["bola"], wid, True)
        await W.group_decide(w.db, r, w.users["chike"], wid, True)
        await W.director_decide(w.db, r, w.users["dir1"], wid, True)

        # approved but not claimed yet: nobody has been given this payment
        with pytest.raises(GroupError) as e:
            await W.payout_account(w.db, w.users["dir2"], wid)
        assert e.value.code == "not_your_payment"

        await W.claim(w.db, r, w.users["dir2"], wid)

        # another director cannot see it
        with pytest.raises(GroupError) as e:
            await W.payout_account(w.db, w.users["dir3"], wid)
        assert e.value.status == 403

        # the claiming director gets the real, unmasked account
        out = await W.payout_account(w.db, w.users["dir2"], wid)
        assert out["account_number"] == ben.account_number and "*" not in out["account_number"]
        assert out["account_name"] == ben.account_name and out["bank_name"] == ben.bank_name
        assert out["amount_kobo"] > 0

        looks = (await w.db.execute(select(MgAudit).where(MgAudit.action == "payout_account_viewed"))).scalars().all()
        assert len(looks) == 1 and looks[0].actor_id == w.users["dir2"].id

        await w.db.rollback()
    run(go())

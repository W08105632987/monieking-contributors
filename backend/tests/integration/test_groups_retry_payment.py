"""A bank transfer that failed can be paid again (twice over), and the books stay right after every failure.

Before the fix, recording the payment again was refused ("already recorded"), and even past that the books' unique keys on
(group, reference, entry type) and on the fee reference would have rejected it. A stuck request also blocked closing the group.
"""
import asyncio

import pytest

from tests.integration import groups_world as GW
from tests.integration.test_groups_flow import _fund_and_pay, _fund_bank, _payout_account

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")


def run(coro):
    return asyncio.run(coro)


def test_failed_transfer_can_be_paid_again_more_than_once():
    async def go():
        from sqlalchemy import select
        from app.groups import ledger, treasury, withdrawals as W
        from app.groups.models import MgDispute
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

        async def pay(director, ref, initiator, approver):
            await W.claim(w.db, r, w.users[director], wid)
            return await W.mark_paid(w.db, r, w.users[director], wid, bank_reference=ref, payment_details="transfer", proof_ref=f"proofs/{ref}.pdf",
                                     transfer_initiator_id=w.users[initiator].id, transfer_approver_id=w.users[approver].id)

        async def fail(by="bola"):
            await W.raise_dispute(w.db, w.users[by], wid, "The money never arrived")
            d = (await w.db.execute(select(MgDispute).where(MgDispute.withdrawal_id == wid, MgDispute.status == "open"))).scalars().first()
            out = await W.resolve_dispute(w.db, r, w.users["risk"], d.id, "transfer_failed", "The bank bounced the transfer")
            assert out["status"] == "approved"
            assert await ledger.balance(w.db, g.id) == 2_500_000            # everything put back
            pos = await treasury.position(w.db, r, True)
            assert all(v for k, v in pos["checks"].items() if isinstance(v, bool)), pos["checks"]

        assert (await pay("dir2", "TRF-A", "dir1", "dir3"))["status"] == "paid_awaiting_confirmation"
        assert await ledger.balance(w.db, g.id) == 1_500_000
        await fail()
        assert (await pay("dir3", "TRF-B", "dir1", "dir2"))["status"] == "paid_awaiting_confirmation"        # the second attempt is accepted
        await fail()                                                                                          # and its failure reverses ONLY the second attempt
        assert (await pay("dir2", "TRF-C", "dir1", "dir3"))["status"] == "paid_awaiting_confirmation"
        assert await ledger.balance(w.db, g.id) == 1_500_000
        out = await W.confirm_receipt(w.db, w.users["bola"], wid)
        assert out["status"] == "confirmed"

        pos = await treasury.position(w.db, r, True)
        assert all(v for k, v in pos["checks"].items() if isinstance(v, bool)), pos["checks"]
        rev = await treasury.revenue(w.db, True)
        assert rev["withdrawal_charges_unsettled_kobo"] == 10_000          # the 1% was charged once, not three times
        await w.db.rollback()                                               # release the session so the next test can reset the schema
    run(go())

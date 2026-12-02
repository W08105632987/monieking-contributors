"""MonieKing Groups against a real Postgres and the real migration.

Run:  TEST_DATABASE_URL=postgresql+asyncpg://.../monieking_test pytest tests/integration/test_groups_flow.py
"""
import asyncio
from datetime import date, timedelta

import pytest

from tests.integration import groups_world as GW

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")
N = GW.NAIRA


def run(coro):
    return asyncio.run(coro)


async def _fund_and_pay(w, g, keys, amount=500_000):
    from app.groups import payments
    out = []
    for k in keys:
        out.append(await payments.contribute(w.db, await GW.rules(w), w.users[k], g.id, amount))
    return out


async def _payout_account(w, g):
    from app.groups import beneficiaries, service
    r = await GW.rules(w)
    await GW.setting(w, "beneficiary_wait_hours", "0")
    r = await GW.rules(w)
    b = await beneficiaries.submit(w.db, r, w.users["ada"], g, {"kind": "group_account", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"}, resolver=GW.resolver("OBI FAMILY FUND"))
    assert b.name_match and b.status == "pending_review"
    await beneficiaries.review(w.db, r, w.users["fin1"], b, True, "documents seen")
    assert b.status == "active", b.status
    return b


async def _fund_bank(w, amount):
    from app.groups import treasury
    r = await GW.rules(w)
    s = await treasury.record_sweep(w.db, r, w.users["fin1"], direction="to_bank", amount_kobo=amount, transfer_date=date.today(), reference="MONNIFY-TRF-1", proof_ref="proofs/sweep1.pdf")
    await treasury.confirm_sweep(w.db, r, w.users["fin2"], s.id, True)


def test_whole_life_of_a_group_and_its_money():
    async def go():
        from sqlalchemy import text
        from app.groups import admin, ledger, payments, treasury, withdrawals as W
        w = await GW.build()
        await GW.setting(w, "first_withdrawal_wait_days", "0")
        g = await GW.make_live_group(w)
        assert g.status == "active" and g.is_test is True           # test money until management switches real money on
        r = await GW.rules(w)

        # five members pay ₦5,000 each
        receipts = await _fund_and_pay(w, g, ["ada", "bola", "chike", "dayo", "eze"])
        assert all(x["status"] == "completed" for x in receipts)
        assert await ledger.balance(w.db, g.id) == 2_500_000
        pos = await treasury.position(w.db, r, True)
        assert pos["held_in_monnify_for_groups_kobo"] == 2_500_000 and pos["owed_to_groups_kobo"] == 2_500_000
        assert all(v for k, v in pos["checks"].items() if isinstance(v, bool)), pos["checks"]

        # the same payment key twice pays once
        a = await payments.contribute(w.db, r, w.users["ada"], g.id, 500_000, idempotency_key="k1")
        b = await payments.contribute(w.db, r, w.users["ada"], g.id, 500_000, idempotency_key="k1")
        assert a["reference"] == b["reference"] and await ledger.balance(w.db, g.id) == 3_000_000

        # money is moved to the Cooperative bank by hand, and a second person confirms it arrived
        await _fund_bank(w, 3_000_000)
        pos = await treasury.position(w.db, r, True)
        assert pos["expected_cooperative_bank_kobo"] == 3_000_000 and pos["held_in_monnify_for_groups_kobo"] == 0

        ben = await _payout_account(w, g)
        wd = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=2_000_000, purpose="Roof repair deposit", beneficiary_id=ben.id)
        assert wd["status"] == "pending_group_approval" and wd["fee_kobo"] == 20_000 and wd["net_kobo"] == 1_980_000   # 1% charge, beneficiary bears it
        wid = wd["id"]
        assert await ledger.available(w.db, g.id) == 1_000_000             # the promised money cannot be requested twice

        with pytest.raises(Exception) as e:                                   # nobody approves their own request
            await W.group_decide(w.db, r, w.users["ada"], wid, True)
        assert "own request" in str(e.value)
        await W.group_decide(w.db, r, w.users["bola"], wid, True)
        with pytest.raises(Exception):
            await W.group_decide(w.db, r, w.users["bola"], wid, True)       # no double vote
        out = await W.group_decide(w.db, r, w.users["chike"], wid, True)
        assert out["status"] == "awaiting_monieking_approval"

        with pytest.raises(Exception):
            await W.director_decide(w.db, r, w.users["ada"], wid, True)      # only directors
        out = await W.director_decide(w.db, r, w.users["dir1"], wid, True)
        assert out["status"] == "approved"                                    # N20,000 is under N1,000,000: one director

        out = await W.claim(w.db, r, w.users["dir2"])if False else await W.claim(w.db, r, w.users["dir2"], wid)
        assert out["status"] == "processing" and out["claimed_by"] == str(w.users["dir2"].id)
        with pytest.raises(Exception) as e:
            await W.claim(w.db, r, w.users["dir3"], wid)                      # one owner at a time
        assert "claimed" in str(e.value).lower() or "approved" in str(e.value).lower()

        with pytest.raises(Exception):                                         # no receipt, no payment
            await W.mark_paid(w.db, r, w.users["dir2"], wid, bank_reference="TRF123", payment_details="x", proof_ref="", transfer_initiator_id=w.users["dir1"].id, transfer_approver_id=w.users["dir3"].id)
        with pytest.raises(Exception):                                         # the two bank directors must differ
            await W.mark_paid(w.db, r, w.users["dir2"], wid, bank_reference="TRF123", payment_details="x", proof_ref="p.pdf", transfer_initiator_id=w.users["dir1"].id, transfer_approver_id=w.users["dir1"].id)
        with pytest.raises(Exception):                                         # only the claiming director records it
            await W.mark_paid(w.db, r, w.users["dir3"], wid, bank_reference="TRF123", payment_details="x", proof_ref="p.pdf", transfer_initiator_id=w.users["dir1"].id, transfer_approver_id=w.users["dir3"].id)
        out = await W.mark_paid(w.db, r, w.users["dir2"], wid, bank_reference="TRF123", payment_details="GTB transfer", proof_ref="proofs/trf123.pdf",
                                transfer_initiator_id=w.users["dir1"].id, transfer_approver_id=w.users["dir3"].id)
        assert out["status"] == "paid_awaiting_confirmation"

        assert await ledger.balance(w.db, g.id) == 1_000_000                  # 3,000,000 - 2,000,000 gross
        pos = await treasury.position(w.db, r, True)
        assert pos["expected_cooperative_bank_kobo"] == 3_000_000 - 1_980_000 and pos["owed_to_monieking_kobo"] == 20_000
        assert all(v for k, v in pos["checks"].items() if isinstance(v, bool)), pos["checks"]

        out = await W.confirm_receipt(w.db, w.users["bola"], wid)
        assert out["status"] == "confirmed"

        # MonieKing's 1% is its own income, settled monthly with proof, never mixed with group money
        rev = await treasury.revenue(w.db, True)
        assert rev["withdrawal_fee"]["amount_kobo"] == 20_000 and rev["withdrawal_charges_unsettled_kobo"] == 20_000
        with pytest.raises(Exception):
            await treasury.settle_fees(w.db, r, w.users["fin1"], w.users["fin1"].id, period_label="2026-12", reference="S1", proof_ref="p")
        st = await treasury.settle_fees(w.db, r, w.users["fin1"], w.users["fin2"].id, period_label="2026-12", reference="FEE-SETTLE-1", proof_ref="proofs/fees.pdf")
        assert st["amount_kobo"] == 20_000
        pos = await treasury.position(w.db, r, True)
        assert pos["owed_to_monieking_kobo"] == 0 and pos["expected_cooperative_bank_kobo"] == 3_000_000 - 1_980_000 - 20_000
        assert all(v for k, v in pos["checks"].items() if isinstance(v, bool))

        # the books can never be edited or deleted
        await w.db.commit()
        for stmt in ("UPDATE mg_journal SET delta_kobo = 1", "DELETE FROM mg_journal", "UPDATE mg_treasury_journal SET delta_kobo = 1", "DELETE FROM mg_audit",
                     "UPDATE mg_fee_ledger SET amount_kobo = 1", "DELETE FROM mg_withdrawal_events"):
            with pytest.raises(Exception) as e:
                await w.db.execute(text(stmt))
            assert "append-only" in str(e.value)
            await w.db.rollback()
    run(go())

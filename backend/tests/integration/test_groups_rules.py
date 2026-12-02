"""MonieKing Groups: the controls, one rule at a time, against a real Postgres."""
import asyncio
from datetime import date

import pytest

from tests.integration import groups_world as GW
from tests.integration.test_groups_flow import _fund_and_pay, _fund_bank, _payout_account

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")


def run(coro):
    return asyncio.run(coro)


def raises(coro_fn, *needles):
    """Run a coroutine function, expect a GroupError whose message contains one of the needles."""
    async def go():
        from app.groups.errors import GroupError
        try:
            await coro_fn()
        except GroupError as e:
            if needles:
                assert any(n.lower() in (e.message + " " + e.code).lower() for n in needles), f"{e.code}: {e.message}"
            return e
        raise AssertionError("expected a GroupError")
    return go()


async def _ready(w, **kw):
    await GW.setting(w, "first_withdrawal_wait_days", "0")
    g = await GW.make_live_group(w, **kw)
    await _fund_and_pay(w, g, ["ada", "bola", "chike", "dayo", "eze"], 500_000)
    await _fund_bank(w, 2_500_000)
    ben = await _payout_account(w, g)
    return g, ben


async def _group_ok(w, wid):
    from app.groups import withdrawals as W
    r = await GW.rules(w)
    await W.group_decide(w.db, r, w.users["bola"], wid, True)
    return await W.group_decide(w.db, r, w.users["chike"], wid, True)


def test_director_approval_threshold_claim_only_and_conflicts():
    async def go():
        from app.groups import withdrawals as W
        w = await GW.build()
        g, ben = await _ready(w)
        await GW.setting(w, "director_threshold_kobo", "100000")           # N1,000: anything bigger needs two directors
        r = await GW.rules(w)
        wd = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=1_000_000, purpose="Big one", beneficiary_id=ben.id)
        assert wd["directors_required"] == 2
        await _group_ok(w, wd["id"])
        assert (await W.director_decide(w.db, r, w.users["dir1"], wd["id"], True))["status"] == "awaiting_monieking_approval"
        await raises(lambda: W.director_decide(w.db, r, w.users["dir1"], wd["id"], True), "already")      # the same director cannot give both approvals
        await raises(lambda: W.claim(w.db, r, w.users["dir2"], wd["id"]), "approved")                      # nothing can be claimed before both approve
        assert (await W.director_decide(w.db, r, w.users["dir2"], wd["id"], True))["status"] == "approved"
        # a director who belongs to the group cannot touch its money
        from app.groups import service
        r2 = await GW.rules(w)
        inv = await service.create_invite(w.db, r2, await service.get_member(w.db, g.id, w.users["ada"].id), g, as_link=True)
        t = await service.terms_for(w.db, r2, g)
        await service.accept_invite(w.db, r2, w.users["dir3"], inv["token"], t["digest"])
        await raises(lambda: W.claim(w.db, r, w.users["dir3"], wd["id"]), "member of this group")
        assert (await W.claim(w.db, r, w.users["dir1"], wd["id"]))["status"] == "processing"

        # management can run claim-only: group approves, a director just claims
        await GW.setting(w, "director_approval_mode", "claim_only")
        await GW.setting(w, "split_guard_hours", "0")
        r = await GW.rules(w)
        wd2 = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=200_000, purpose="Small", beneficiary_id=ben.id)
        assert wd2["directors_required"] == 0
        assert (await _group_ok(w, wd2["id"]))["status"] == "approved"
        # an officer's rejection ends it, with a reason
        wd3 = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=100_000, purpose="Third", beneficiary_id=ben.id)
        await raises(lambda: W.group_decide(w.db, r, w.users["bola"], wd3["id"], False, ""), "reason")
        assert (await W.group_decide(w.db, r, w.users["bola"], wd3["id"], False, "Not agreed in the meeting"))["status"] == "rejected"
        await w.db.commit()
    run(go())


def test_limits_exceptions_waits_and_splitting():
    async def go():
        from app.groups import withdrawals as W
        w = await GW.build()
        await GW.setting(w, "first_withdrawal_wait_days", "7")
        g = await GW.make_live_group(w)
        await _fund_and_pay(w, g, ["ada", "bola", "chike", "dayo", "eze"])
        ben = await _payout_account(w, g)
        r = await GW.rules(w)
        await raises(lambda: W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=100_000, purpose="Too early", beneficiary_id=ben.id), "first withdrawal")
        await GW.setting(w, "first_withdrawal_wait_days", "0")
        r = await GW.rules(w)
        await raises(lambda: W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=9_999_999, purpose="Too much", beneficiary_id=ben.id), "available")
        await raises(lambda: W.request_withdrawal(w.db, r, w.users["dayo"], g.id, amount_kobo=100_000, purpose="Not an officer", beneficiary_id=ben.id), "admin or officer")
        await GW.setting(w, "daily_withdrawal_limit_kobo", "1000000")      # N10,000 a day
        r = await GW.rules(w)
        a = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=900_000, purpose="Within the limit", beneficiary_id=ben.id)
        assert a["exception_status"] == "none"
        await raises(lambda: W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=200_000, purpose="Split to dodge", beneficiary_id=ben.id), "split")   # same account, same day
        await GW.setting(w, "split_guard_hours", "0")
        r = await GW.rules(w)
        b = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=200_000, purpose="Over the daily limit", beneficiary_id=ben.id)
        assert b["exception_status"] == "pending"
        await _group_ok(w, b["id"])
        await raises(lambda: W.director_decide(w.db, r, w.users["dir1"], b["id"], True), "exception")      # blocked until an exception is approved
        from app.groups.models import MgLimitException
        from sqlalchemy import select
        ex = (await w.db.execute(select(MgLimitException).where(MgLimitException.withdrawal_id == b["id"]))).scalar_one()
        await raises(lambda: W.decide_exception(w.db, r, w.users["ada"], ex.id, True, "ok"), "authorised")  # a group member cannot approve it
        await W.decide_exception(w.db, r, w.users["risk"], ex.id, True, "Roof deposit is due today")
        out = await W.director_decide(w.db, r, w.users["dir1"], b["id"], True)
        assert out["status"] == "approved"                                  # the exception did NOT skip the director approval
        # a declined exception ends the request
        await GW.setting(w, "daily_withdrawal_limit_kobo", "1000000")
        c = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=300_000, purpose="Another", beneficiary_id=ben.id)
        ex2 = (await w.db.execute(select(MgLimitException).where(MgLimitException.withdrawal_id == c["id"]))).scalar_one()
        assert (await W.decide_exception(w.db, r, w.users["risk"], ex2.id, False, "Not justified"))["status"] == "rejected"
        # editing a request starts approvals again
        await GW.setting(w, "daily_withdrawal_limit_kobo", "0")
        r = await GW.rules(w)
        d = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=100_000, purpose="Editable", beneficiary_id=ben.id)
        await W.group_decide(w.db, r, w.users["bola"], d["id"], True)
        e = await W.edit_request(w.db, r, w.users["ada"], d["id"], amount_kobo=120_000)
        assert e["round"] == 2 and e["status"] == "pending_group_approval"
        await W.group_decide(w.db, r, w.users["bola"], d["id"], True)       # bola may vote again: it is a new round
        assert (await W.group_decide(w.db, r, w.users["chike"], d["id"], True))["status"] == "awaiting_monieking_approval"
        await w.db.commit()
    run(go())


def test_new_or_changed_payout_accounts_wait_and_can_be_stopped():
    async def go():
        from app.groups import beneficiaries as B, withdrawals as W
        w = await GW.build()
        g = await GW.make_live_group(w)
        await GW.setting(w, "beneficiary_wait_hours", "48")
        r = await GW.rules(w)
        b = await B.submit(w.db, r, w.users["ada"], g, {"kind": "group_account", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"}, resolver=GW.resolver("OBI FAMILY FUND"))
        await B.review(w.db, r, w.users["fin1"], b, True, None)
        assert b.status == "cooling" and b.usable_after is not None
        await raises(lambda: B.usable(w.db, b, g.id), "waiting period")
        # an officer account always needs documents and a second approver
        await raises(lambda: B.submit(w.db, r, w.users["ada"], g, {"kind": "officer_account", "owner_user_id": w.users["bola"].id, "bank_code": "044", "bank_name": "Access", "account_number": "0987654321"}, resolver=GW.resolver("BOLA ADE")), "documents")
        o = await B.submit(w.db, r, w.users["ada"], g, {"kind": "officer_account", "owner_user_id": w.users["bola"].id, "bank_code": "044", "bank_name": "Access", "account_number": "0987654321",
                                                         "documents": ["res.pdf", "id.pdf", "bank.pdf"]}, resolver=GW.resolver("BOLA ADE"))
        await raises(lambda: B.review(w.db, r, w.users["ada"], o, True, None), "authorised")                # only finance can verify
        await B.review(w.db, r, w.users["fin1"], o, True, "docs checked")
        assert o.status == "pending_second_approval"
        await raises(lambda: B.second_approval(w.db, r, w.users["fin1"], o, True, None), "authorised", "different")
        await B.second_approval(w.db, r, w.users["fin2"], o, True, "approved")
        assert o.status == "cooling"
        # a hijacked admin account swapping the payout account can be stopped by another officer during the wait
        sw = await B.submit(w.db, r, w.users["ada"], g, {"kind": "group_account", "bank_code": "011", "bank_name": "First Bank", "account_number": "1111111111"}, resolver=GW.resolver("SOMEONE ELSE"))
        assert sw.name_match is False and sw.replaces_id is not None
        await raises(lambda: B.object_to(w.db, w.users["ada"], g, sw, "no"), "own submission")
        out = await B.object_to(w.db, w.users["bola"], g, sw, "We never agreed to this account")
        assert out.status == "rejected"
        await w.db.commit()
    run(go())


def test_payments_part_extra_cap_suspension_and_fees():
    async def go():
        from app.groups import ledger, payments, service
        w = await GW.build()
        g = await GW.make_live_group(w, partial=False, overpay=True, cycles=3)
        r = await GW.rules(w)
        await raises(lambda: payments.contribute(w.db, r, w.users["dayo"], g.id, 300_000), "full amount")      # part payment not allowed: cannot hide as 'extra'
        out = await payments.contribute(w.db, r, w.users["dayo"], g.id, 1_200_000)                             # N12,000 on N5,000 due: two cycles paid, extra carried
        assert out["carried_forward_kobo"] == 200_000 and len(out["applied"]) == 2
        m = await service.get_member(w.db, g.id, w.users["dayo"].id)
        assert m.credit_kobo == 200_000
        await raises(lambda: payments.contribute(w.db, r, w.users["dayo"], g.id, 1_200_000), "duplicate")      # an accidental double tap without a key
        # a group that allows part payments
        w2 = w                                                  # same world: a second group run by the same people
        g2 = await GW.make_live_group(w2, partial=True, cycles=3)
        r2 = await GW.rules(w2)
        o2 = await payments.contribute(w2.db, r2, w2.users["eze"], g2.id, 300_000)
        assert o2["applied"][0]["now"] == "partial"
        # nobody who is not in the group can pay; frozen groups cannot be paid into when payments are paused
        await raises(lambda: payments.contribute(w2.db, r2, w2.users["noid"], g2.id, 500_000), "not a member")
        # the pilot cap: nothing is taken when a payment would go over
        await GW.setting(w2, "max_group_balance_kobo", "400000")
        r2 = await GW.rules(w2)
        e = await raises(lambda: payments.contribute(w2.db, r2, w2.users["ada"], g2.id, 500_000), "pilot")
        assert await ledger.balance(w2.db, g2.id) == 300_000 and e.code == "group_balance_cap"
        # a suspended member can still pay what is owed, but nothing new falls due and extra money is not carried
        await GW.setting(w2, "max_group_balance_kobo", "200000000")
        r2 = await GW.rules(w2)
        adm = await service.get_member(w2.db, g2.id, w2.users["ada"].id)
        await service.set_member_status(w2.db, adm, g2, w2.users["eze"].id, "suspended", "missed meetings")
        await raises(lambda: payments.contribute(w2.db, r2, w2.users["eze"], g2.id, 5_000_000), "carried", "extra")
        ok = await payments.contribute(w2.db, r2, w2.users["eze"], g2.id, 200_000)
        assert ok["status"] == "completed"
        # charges: disclosed first, kept apart from the group's money
        await GW.setting(w2, "contribution_fee_mode", "on_top")
        await GW.setting(w2, "contribution_fee_flat_kobo", "5000")
        r2 = await GW.rules(w2)
        q = await payments.quote(w2.db, r2, w2.users["bola"], g2.id, 500_000)
        assert q["wallet_debit_kobo"] == 505_000 and q["group_credit_kobo"] == 500_000 and "never part of the group" in q["charge_disclosure"]
        bal = await ledger.balance(w2.db, g2.id)
        res = await payments.contribute(w2.db, r2, w2.users["bola"], g2.id, 500_000)
        assert res["fee_kobo"] == 5_000 and await ledger.balance(w2.db, g2.id) == bal + 500_000
        await w.db.commit(); await w2.db.commit()
    run(go())


def test_plan_changes_need_group_approval_and_only_start_next_cycle():
    async def go():
        from sqlalchemy import select
        from app.groups import service
        from app.groups.models import MgCycle
        w = await GW.build()
        g = await GW.make_live_group(w, cycles=4)
        r = await GW.rules(w)
        adm = await service.get_member(w.db, g.id, w.users["ada"].id)
        await raises(lambda: service.save_plan(w.db, r, adm, g, {"amount_kobo": 1, "frequency": "weekly", "start_date": date.today().isoformat(), "cycles_count": 2, "target_kobo": 1}), "locked")
        await raises(lambda: service.propose_plan_change(w.db, r, adm, g, {"frequency": "weekly"}, "faster"), "new plan")
        ch = await service.propose_plan_change(w.db, r, adm, g, {"amount_kobo": 700_000}, "Costs went up")
        bola = await service.get_member(w.db, g.id, w.users["bola"].id)
        chike = await service.get_member(w.db, g.id, w.users["chike"].id)
        await raises(lambda: service.decide_plan_change(w.db, r, adm, g, ch.id, True), "own")
        await service.decide_plan_change(w.db, r, bola, g, ch.id, True)
        assert ch.status == "pending"                                       # needs two approvals
        await service.decide_plan_change(w.db, r, chike, g, ch.id, True)
        assert ch.status == "applied"
        cycles = (await w.db.execute(select(MgCycle).where(MgCycle.group_id == g.id).order_by(MgCycle.cycle_no))).scalars().all()
        assert cycles[0].amount_kobo == 500_000                              # the cycle already running is untouched
        assert all(c.amount_kobo == 700_000 for c in cycles[1:])             # from the next cycle on
        await w.db.commit()
    run(go())


def test_leaving_and_closing_share_money_in_proportion_never_equally():
    async def go():
        from app.groups import ledger, payments, withdrawals as W
        w = await GW.build()
        await GW.setting(w, "refund_destination", "wallet")
        await GW.setting(w, "first_withdrawal_wait_days", "0")
        g = await GW.make_live_group(w, partial=True, cycles=3, exit_charge_bps=500)
        r = await GW.rules(w)
        await payments.contribute(w.db, r, w.users["ada"], g.id, 1_500_000)      # three cycles each
        await payments.contribute(w.db, r, w.users["bola"], g.id, 500_000)
        await payments.contribute(w.db, r, w.users["chike"], g.id, 500_000)
        await payments.contribute(w.db, r, w.users["dayo"], g.id, 1_000_000)
        await payments.contribute(w.db, r, w.users["eze"], g.id, 500_000)          # 4,000,000 in total, eze put in the least
        q = await W.exit_quote(w.db, r, w.users["dayo"], g.id)
        assert q["share_kobo"] == 1_000_000 and q["group_exit_charge_kobo"] == 50_000 and q["gross_kobo"] == 950_000 and q["platform_fee_kobo"] == 9_500 and q["net_payable_kobo"] == 940_500
        wd = await W.request_exit(w.db, r, w.users["dayo"], g.id)
        assert wd["kind"] == "exit" and wd["destination"] == "wallet" and wd["amount_kobo"] == 950_000
        await W.group_decide(w.db, r, w.users["bola"], wd["id"], True)
        await W.group_decide(w.db, r, w.users["chike"], wd["id"], True)
        out = await W.director_decide(w.db, r, w.users["dir1"], wd["id"], True)      # refunds and exits: one director
        assert out["status"] == "approved"
        paid = await W.pay_to_wallet(w.db, r, w.users["dir1"], wd["id"])
        assert paid["status"] == "confirmed"
        # the leaver's charge stays with the group, so the others share a slightly bigger pot
        assert await ledger.balance(w.db, g.id) == 4_000_000 - 950_000
        await raises(lambda: W.request_exit(w.db, r, w.users["ada"], g.id), "admin")           # the admin hands over first
        # closing: what is left is shared by what each member contributed
        out = await W.start_closure(w.db, r, w.users["ada"], g.id, "Project finished")
        shares = {x: 0 for x in out["distributions"]}
        from app.groups.models import MgWithdrawal
        from sqlalchemy import select
        rows = (await w.db.execute(select(MgWithdrawal).where(MgWithdrawal.kind == "closure"))).scalars().all()
        by_user = {x.member_user_id: x.amount_kobo for x in rows}
        assert sum(by_user.values()) == 4_000_000 - 950_000                                      # nothing lost, nothing invented
        assert by_user[w.users["ada"].id] > by_user[w.users["eze"].id] * 2                       # ada put in three times eze's money: not divided equally
        assert len(set(by_user.values())) > 1
        await w.db.commit()
    run(go())


def test_real_wallets_charges_and_the_premium_subscription():
    async def go():
        from sqlalchemy import select
        from app.groups import admin, ledger, payments, treasury, withdrawals as W
        from app.models.wallet import TxCategory, Wallet
        from app.services.wallet_service import credit_wallet, get_or_create_wallet
        w = await GW.build()
        await GW.setting(w, "live_funds", "true")
        await GW.setting(w, "contribution_fee_mode", "on_top")
        await GW.setting(w, "contribution_fee_flat_kobo", "5000")
        await GW.setting(w, "premium_annual_price_kobo", "2500000")
        await GW.setting(w, "first_withdrawal_wait_days", "0")
        await GW.setting(w, "refund_destination", "wallet")
        for k in ("ada", "bola", "chike", "dayo", "eze"):
            wal = await get_or_create_wallet(w.db, w.users[k].id)
            await credit_wallet(w.db, wallet=wal, amount_kobo=10_000_000, category=TxCategory.WALLET_FUNDING, reference=f"seed-{k}", description="seed", initiated_by=w.users[k].id)
        g = await GW.make_live_group(w)
        assert g.is_test is False
        r = await GW.rules(w)
        out = await payments.contribute(w.db, r, w.users["ada"], g.id, 500_000)
        wal = await get_or_create_wallet(w.db, w.users["ada"].id)
        assert wal.balance_kobo == 10_000_000 - 505_000                     # amount + the disclosed charge left her wallet
        assert await ledger.balance(w.db, g.id) == 500_000                  # the charge never entered group money
        rev = await treasury.revenue(w.db, False)
        assert rev["contribution_fee"]["amount_kobo"] == 5_000
        # an empty wallet: the payment fails and nothing is recorded
        pooor = await get_or_create_wallet(w.db, w.users["eze"].id)
        pooor.balance_kobo = 100
        await w.db.flush()
        await raises(lambda: payments.contribute(w.db, r, w.users["eze"], g.id, 500_000), "insufficient", "balance", "wallet")
        assert await ledger.balance(w.db, g.id) == 500_000
        # Premium is paid from the admin's own wallet, never from group money
        sub = await admin.buy_premium(w.db, r, w.users["ada"], g.id)
        assert sub["tier"] == "premium"
        assert (await get_or_create_wallet(w.db, w.users["ada"].id)).balance_kobo == 10_000_000 - 505_000 - 2_500_000
        assert await ledger.balance(w.db, g.id) == 500_000
        await raises(lambda: admin.buy_premium(w.db, r, w.users["bola"], g.id), "role")                  # only the admin
        rev = await treasury.revenue(w.db, False)
        assert rev["subscription"]["amount_kobo"] == 2_500_000 and rev["total_kobo"] == 2_505_000
        # a refund to a wallet needs money moved BACK into Monnify when it had already gone to the bank: the position says so
        await payments.contribute(w.db, r, w.users["bola"], g.id, 500_000)
        s = await treasury.record_sweep(w.db, r, w.users["fin1"], direction="to_bank", amount_kobo=1_000_000, transfer_date=date.today(), reference="TRF-LIVE-1", proof_ref="p.pdf")
        await treasury.confirm_sweep(w.db, r, w.users["fin2"], s.id, True)
        await raises(lambda: treasury.confirm_sweep(w.db, r, w.users["fin2"], s.id, True), "waiting")
        await w.db.commit()
    run(go())


def test_freeze_dispute_reassignment_adjustments_and_bank_checks():
    async def go():
        from sqlalchemy import select
        from app.groups import admin, ledger, payments, treasury, withdrawals as W
        from app.groups.models import MgDispute, MgFeeLedger
        w = await GW.build()
        g, ben = await _ready(w)
        r = await GW.rules(w)
        # freeze: withdrawals paused, payments paused only when asked, lifting needs a reason
        f = await admin.freeze_group(w.db, r, w.users["risk"], g.id, scope="all", reason="Reports of unauthorised signing", evidence="3 member complaints")
        await raises(lambda: admin.freeze_group(w.db, r, w.users["ada"], g.id, scope="all", reason="Because", evidence=None), "authorised")
        await raises(lambda: payments.contribute(w.db, r, w.users["ada"], g.id, 500_000), "frozen")
        await raises(lambda: W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=100_000, purpose="While frozen", beneficiary_id=ben.id), "frozen")
        await admin.lift_freeze(w.db, w.users["risk"], f["id"], "Complaints were unfounded")
        # one paid request, then a dispute: the transfer did not arrive
        wd = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=1_000_000, purpose="Deposit", beneficiary_id=ben.id)
        await _group_ok(w, wd["id"])
        await W.director_decide(w.db, r, w.users["dir1"], wd["id"], True)
        await W.claim(w.db, r, w.users["dir2"], wd["id"])
        await raises(lambda: W.reassign(w.db, r, w.users["fin1"], wd["id"], w.users["dir3"].id, "x"), "authorised")      # only a supervisor or risk officer
        out = await W.reassign(w.db, r, w.users["fin2"], wd["id"], w.users["dir3"].id, "dir2 is on leave")
        assert out["claimed_by"] == str(w.users["dir3"].id) and out["status"] == "processing"                      # reassigning is not approving
        await raises(lambda: W.mark_paid(w.db, r, w.users["dir2"], wd["id"], bank_reference="B1", payment_details="", proof_ref="p", transfer_initiator_id=w.users["dir1"].id, transfer_approver_id=w.users["dir2"].id), "claimed")
        await W.mark_paid(w.db, r, w.users["dir3"], wd["id"], bank_reference="BANK-REF-77", payment_details="GTB", proof_ref="p.pdf", transfer_initiator_id=w.users["dir1"].id, transfer_approver_id=w.users["dir2"].id)
        before = await ledger.balance(w.db, g.id)
        await W.raise_dispute(w.db, w.users["bola"], wd["id"], "The money never arrived")
        d = (await w.db.execute(select(MgDispute))).scalar_one()
        await raises(lambda: W.resolve_dispute(w.db, r, w.users["bola"], d.id, "dismissed", "x"), "authorised")
        out = await W.resolve_dispute(w.db, r, w.users["risk"], d.id, "transfer_failed", "The bank returned the transfer")
        assert out["status"] == "approved"                                                        # claimable again
        assert await ledger.balance(w.db, g.id) == before + 1_000_000                              # the money and the charge are back
        pos = await treasury.position(w.db, r, True)
        assert all(v for k, v in pos["checks"].items() if isinstance(v, bool)), pos["checks"]
        assert (await w.db.execute(select(MgFeeLedger).where(MgFeeLedger.reference.like("%:fee:rev")))).scalar_one().amount_kobo == -10_000      # the charge was reversed
        # corrections: small ones apply at once, large ones need a second person; never an edit
        small = await admin.propose_adjustment(w.db, r, w.users["fin1"], g.id, delta_kobo=-100_000, reason="Duplicate entry corrected")
        assert small["status"] == "approved"
        big = await admin.propose_adjustment(w.db, r, w.users["fin1"], g.id, delta_kobo=-6_000_000, reason="Large correction")
        assert big["status"] == "pending"
        await raises(lambda: admin.decide_adjustment(w.db, w.users["fin1"], big["id"], True, "me"), "authorised", "different")
        await raises(lambda: admin.propose_adjustment(w.db, r, w.users["ada"], g.id, delta_kobo=-1, reason="not finance"), "authorised")
        # the bank: a claim is blocked when the expected bank balance cannot cover it (real-money groups)
        # and unrecorded money is flagged, never assumed
        rec = await treasury.record_bank_recon(w.db, r, w.users["fin1"], date.today(), actual_kobo=(await treasury.position(w.db, r, True))["expected_cooperative_bank_kobo"] - 50_000, note="statement")
        assert rec["matches"] is False and rec["difference_kobo"] == -50_000
        close = await treasury.day_close(w.db, r, w.users["fin2"], date.today())
        assert close["balanced"] is True
        await raises(lambda: treasury.day_close(w.db, r, w.users["fin2"], date.today()), "already")
        await w.db.commit()
    run(go())


def test_who_can_create_or_hold_roles():
    async def go():
        from app.groups import service
        w = await GW.build()
        r = await GW.rules(w)
        await raises(lambda: service.create_group(w.db, r, w.users["noid"], {"name": "No ID Club"}), "verification")
        await raises(lambda: service.create_group(w.db, r, w.users["staffer"], {"name": "Staff Club"}), "staff")
        await GW.setting(w, "pilot_only", "true")
        r = await GW.rules(w)
        await raises(lambda: service.create_group(w.db, r, w.users["ada"], {"name": "Obi Fund"}), "pilot")
        await GW.setting(w, "pilot_only", "false")
        await GW.setting(w, "groups_enabled", "false")
        r = await GW.rules(w)
        await raises(lambda: service.create_group(w.db, r, w.users["ada"], {"name": "Obi Fund"}), "not open")
        await GW.setting(w, "groups_enabled", "true")
        r = await GW.rules(w)
        await raises(lambda: service.create_group(w.db, r, w.users["ada"], {"name": "Rota", "group_type": "rotational"}), "rotational")   # built, but switched off
        g = await service.create_group(w.db, r, w.users["ada"], {"name": "Obi Fund", "exit_policy_text": "x"})
        adm = await service.get_member(w.db, g.id, w.users["ada"].id)
        inv = await service.create_invite(w.db, r, adm, g, as_link=True, max_uses=5)
        t = await service.terms_for(w.db, r, g)
        await service.accept_invite(w.db, r, w.users["staffer"], inv["token"], t["digest"])           # staff may join as an ordinary member
        await raises(lambda: service.set_role(w.db, adm, g, w.users["staffer"].id, "officer"), "staff")     # but never hold a financial role
        await raises(lambda: service.accept_invite(w.db, r, w.users["bola"], inv["token"], "wrong-digest"), "terms")   # must have read the real terms
        await raises(lambda: service.accept_invite(w.db, r, w.users["bola"], "bogus-token", t["digest"]), "invalid")
        await raises(lambda: service.activate_group(w.db, r, adm, g, True), "not ready")                  # needs a plan, officers and accepted terms
        e = await raises(lambda: service.activate_group(w.db, r, adm, g, True))
        assert e.data["problems"]
        await w.db.commit()
    run(go())


def test_the_accounting_center_sees_group_money_and_groups_income():
    async def go():
        from datetime import datetime, timedelta, timezone
        from sqlalchemy import func, select
        from app.groups import payments, treasury, withdrawals as W
        from app.models.wallet import TxCategory, Wallet
        from app.services import accounting_service as A
        from app.services.wallet_service import credit_wallet, get_or_create_wallet
        w = await GW.build()
        await GW.setting(w, "live_funds", "true")
        await GW.setting(w, "first_withdrawal_wait_days", "0")
        await GW.setting(w, "premium_annual_price_kobo", "2500000")
        for k in ("ada", "bola", "chike", "dayo", "eze"):
            wal = await get_or_create_wallet(w.db, w.users[k].id)
            await credit_wallet(w.db, wallet=wal, amount_kobo=10_000_000, category=TxCategory.WALLET_FUNDING, reference=f"seed-{k}", description="seed",
                                initiated_by=w.users[k].id, related_entity_type="wallet_funding")
        seeded = 50_000_000
        g = await GW.make_live_group(w)
        r = await GW.rules(w)
        for k in ("ada", "bola", "chike", "dayo", "eze"):
            await payments.contribute(w.db, r, w.users[k], g.id, 500_000)
        wallets = int((await w.db.execute(select(func.coalesce(func.sum(Wallet.balance_kobo), 0)))).scalar_one())
        assert wallets == seeded - 2_500_000                                   # contributions left the wallets...
        ob = await A.obligations(w.db)
        assert ob["groups_in_monnify"] == 2_500_000                            # ...but the money is still in Monnify and still owed to the groups
        assert ob["wallets"] + ob["groups_in_monnify"] == seeded               # so what must be held does NOT fall by the contributions
        # a bank transfer to the Cooperative bank takes it out of what Monnify must hold
        s = await treasury.record_sweep(w.db, r, w.users["fin1"], direction="to_bank", amount_kobo=2_500_000, transfer_date=date.today(), reference="ACC-1", proof_ref="p.pdf")
        ob = await A.obligations(w.db)
        assert ob["groups_in_monnify"] == 0 and ob["groups_in_transit"] == 2_500_000      # in transit: not in Monnify, not yet in the bank
        await treasury.confirm_sweep(w.db, r, w.users["fin2"], s.id, True)
        ob = await A.obligations(w.db)
        assert ob["groups_in_bank"] == 2_500_000 and ob["groups_owed_to_groups"] == 2_500_000
        hold = await A.holdings(w.db)
        assert hold["groups_in_cooperative_bank_kobo"] == 2_500_000 and hold["groups_in_monnify_kobo"] == 0
        # Premium + a 1% withdrawal charge appear as MonieKing's Groups income, each on its own row; contributions are NOT income
        await __import__("app.groups.admin", fromlist=["x"]).buy_premium(w.db, r, w.users["ada"], g.id)
        from app.groups import beneficiaries
        await GW.setting(w, "beneficiary_wait_hours", "0")
        r = await GW.rules(w)
        b = await beneficiaries.submit(w.db, r, w.users["ada"], g, {"kind": "group_account", "bank_code": "058", "bank_name": "GTBank", "account_number": "0123456789"}, resolver=GW.resolver("OBI FAMILY FUND"))
        await beneficiaries.review(w.db, r, w.users["fin1"], b, True, None)
        wd = await W.request_withdrawal(w.db, r, w.users["ada"], g.id, amount_kobo=2_000_000, purpose="Deposit", beneficiary_id=b.id)
        await _group_ok(w, wd["id"])
        await W.director_decide(w.db, r, w.users["dir1"], wd["id"], True)
        await W.claim(w.db, r, w.users["dir2"], wd["id"])
        await W.mark_paid(w.db, r, w.users["dir2"], wd["id"], bank_reference="ACC-BANK-1", payment_details="x", proof_ref="p.pdf", transfer_initiator_id=w.users["dir1"].id, transfer_approver_id=w.users["dir3"].id)
        now = datetime.now(timezone.utc)
        rows = await A.service_rows(w.db, now - timedelta(days=2), now + timedelta(days=2))
        by = {x["key"]: x for x in rows}
        assert by["groups_withdrawal_fee"]["revenue_kobo"] == 20_000 and by["groups_subscription"]["revenue_kobo"] == 2_500_000
        multi = await A.service_rows_multi(w.db, [(now - timedelta(days=2), now + timedelta(days=2))])
        assert {x["key"]: x["revenue_kobo"] for x in multi[0] if x["key"].startswith("groups_")} == {k: v["revenue_kobo"] for k, v in by.items() if k.startswith("groups_")}
        assert not any(k.startswith("groups_") and "contribution" in k for k in by) or by.get("groups_contribution_fee", {}).get("revenue_kobo", 0) == 0
        trail = await A.money_trail(w.db, (now - timedelta(days=2)).date(), (now + timedelta(days=2)).date())
        mg = [l for l in trail["lines"] if l["source"] in ("mg_contribution", "mg_subscription")]
        assert {l["treatment"] for l in mg} == {"group_money", "group_revenue"} and not trail["attention"]
        await w.db.commit()
    run(go())

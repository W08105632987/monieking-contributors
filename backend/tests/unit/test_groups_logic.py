"""MonieKing Groups: the pure rules (fees, schedules, targets, allocation, approvals, fair sharing)."""
from datetime import date, datetime

import pytest

from app.groups import logic as L
from app.groups.defs import BY_KEY, DEFS, SettingError, parse


def test_withdrawal_fee_matches_the_directors_example():
    s = L.withdrawal_split(100_000 * 100, 100)          # N100,000 at 1%
    assert s == {"gross_kobo": 10_000_000, "fee_bps": 100, "fee_kobo": 100_000, "net_kobo": 9_900_000}   # N1,000 fee, N99,000 net


def test_fee_is_configurable_and_never_exceeds_the_amount():
    assert L.withdrawal_split(10_000, 250)["fee_kobo"] == 250
    assert L.withdrawal_split(50, 2000)["fee_kobo"] <= 50
    assert L.withdrawal_split(10_000, 0)["net_kobo"] == 10_000


def test_platform_error_exemption():
    s = L.withdrawal_split(1_000_000, 100, exempt=True)
    assert s["fee_kobo"] == 0 and s["net_kobo"] == 1_000_000


def test_fee_rounds_half_up_in_whole_kobo():
    assert L.percent_of(150, 100) == 2          # 1.5 kobo -> 2
    assert L.percent_of(149, 100) == 1


@pytest.mark.parametrize("mode,debit,credit,fee", [("none", 500_000, 500_000, 0), ("on_top", 502_500, 500_000, 2_500), ("inside", 500_000, 497_500, 2_500)])
def test_contribution_charge_modes(mode, debit, credit, fee):
    c = L.contribution_charge(mode, 500_000, 0, 2_500)
    assert (c["wallet_debit_kobo"], c["group_credit_kobo"], c["fee_kobo"]) == (debit, credit, fee)
    assert c["wallet_debit_kobo"] == c["group_credit_kobo"] + (c["fee_kobo"] if mode == "on_top" else (0 if mode == "none" else c["fee_kobo"]))


def test_due_dates_monthly_clamp_and_anchor():
    ds = L.due_dates(date(2026, 1, 31), "monthly", 4)
    assert ds == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]
    assert L.due_dates(date(2026, 1, 1), "weekly", 3)[-1] == date(2026, 1, 15)
    assert L.due_dates(date(2026, 1, 1), "daily", 3)[-1] == date(2026, 1, 3)


def test_cycles_until():
    assert L.cycles_until(date(2026, 1, 1), "monthly", date(2026, 12, 31)) == 12
    assert L.cycles_until(date(2026, 1, 1), "weekly", date(2026, 1, 28)) == 4
    assert L.cycles_until(date(2026, 2, 1), "daily", date(2026, 1, 1)) == 0


def test_plan_consistency_check_and_the_directors_example():
    # 50 people x N20,000 monthly, target N1,000,000: reached after ONE cycle. Over 12 cycles the figures do not hang together.
    ok = L.plan_warnings(members_now=50, member_limit=50, amount=2_000_000, cycles=1, target=100_000_000, tolerance_pct=10, max_balance=200_000_000, min_amount=10_000)
    assert ok == []
    bad = L.plan_warnings(members_now=50, member_limit=50, amount=2_000_000, cycles=12, target=100_000_000, tolerance_pct=10, max_balance=200_000_000, min_amount=10_000)
    assert [w["code"] for w in bad] == ["target_exceeded_early"]
    unreachable = L.plan_warnings(members_now=3, member_limit=5, amount=100_000, cycles=2, target=100_000_000, tolerance_pct=10, max_balance=0, min_amount=10_000)
    assert unreachable[0]["code"] == "target_unreachable"
    assert L.plan_warnings(members_now=3, member_limit=5, amount=500, cycles=2, target=1000, tolerance_pct=10, max_balance=0, min_amount=10_000)[0]["severity"] == "error"


def test_director_approvals_threshold_rule():
    kw = dict(mode="threshold", threshold=100_000_000, below=1, above=2, refund_n=1)
    assert L.directors_needed(kind="withdrawal", amount=100_000_000, **kw) == 1      # exactly N1,000,000 -> one director
    assert L.directors_needed(kind="withdrawal", amount=100_000_001, **kw) == 2      # above -> two
    assert L.directors_needed(kind="refund", amount=900_000_000, **kw) == 1          # refunds, exits, closure: one director
    assert L.directors_needed(kind="withdrawal", amount=900_000_000, **{**kw, "mode": "claim_only"}) == 0


def test_daily_limit_and_exception():
    assert not L.needs_exception(30_000_000, 20_000_000, 50_000_000)
    assert L.needs_exception(30_000_000, 20_000_001, 50_000_000)
    assert not L.needs_exception(0, 10**12, 0)          # 0 = no limit


def test_withdrawal_state_machine():
    assert L.can_move("pending_group_approval", "approved")
    assert not L.can_move("approved", "paid_awaiting_confirmation")      # cannot be paid without being claimed and processed
    assert not L.can_move("rejected", "approved") and not L.can_move("cancelled", "approved")
    assert L.can_move("processing", "paid_awaiting_confirmation")
    assert L.can_move("paid_awaiting_confirmation", "disputed")
    assert set(L.TRANSITIONS) == set(L.STATUSES)


def test_allocation_oldest_first_partial_and_carry():
    owing = [("a", 500), ("b", 500), ("c", 500)]
    assert L.allocate_payment(owing, 1200, allow_partial=True, allow_overpay=True) == ([("a", 500), ("b", 500), ("c", 200)], 0)
    assert L.allocate_payment(owing, 1200, allow_partial=False, allow_overpay=True) == ([("a", 500), ("b", 500)], 200)   # remainder carried, not a part payment
    assert L.allocate_payment(owing, 2000, allow_partial=False, allow_overpay=True) == ([("a", 500), ("b", 500), ("c", 500)], 500)
    with pytest.raises(L.AllocationError):
        L.allocate_payment(owing, 300, allow_partial=False, allow_overpay=False)     # must pay the full amount
    with pytest.raises(L.AllocationError):
        L.allocate_payment(owing, 2000, allow_partial=True, allow_overpay=False)     # extra money not allowed
    assert L.allocate_payment([], 700, allow_partial=True, allow_overpay=True) == ([], 700)   # nothing due: carried to the next cycle
    with pytest.raises(L.AllocationError):
        L.allocate_payment(owing, 300, allow_partial=False, allow_overpay=True)      # a part payment cannot hide as 'extra money'


def test_obligation_status():
    d, g = date(2026, 3, 1), date(2026, 3, 8)
    assert L.obligation_status(100, 100, date(2026, 4, 1), g) == "paid"
    assert L.obligation_status(100, 0, date(2026, 3, 8), g) == "pending"       # still inside the grace period
    assert L.obligation_status(100, 40, date(2026, 3, 5), g) == "partial"
    assert L.obligation_status(100, 40, date(2026, 3, 9), g) == "overdue"


def test_proportional_split_loses_nothing():
    out = L.proportional_split(1_000_001, {"a": 3, "b": 3, "c": 4})
    assert sum(out.values()) == 1_000_001 and out["c"] >= out["a"]
    assert L.proportional_split(100, {"a": 0, "b": 0}) == {"a": 0, "b": 0}
    even = L.proportional_split(90, {"x": 1, "y": 1, "z": 1})
    assert sorted(even.values()) == [30, 30, 30]
    # a member who paid more gets more: never "divided equally"
    big = L.proportional_split(900, {"x": 100, "y": 200})
    assert big == {"x": 300, "y": 600}


def test_exit_calculation_is_transparent():
    c = L.exit_calc(share_kobo=3_000_000, exit_charge_bps=500, fee_bps=100)
    assert c == {"share_kobo": 3_000_000, "group_exit_charge_kobo": 150_000, "gross_kobo": 2_850_000,
                 "platform_fee_bps": 100, "platform_fee_kobo": 28_500, "net_payable_kobo": 2_821_500}
    assert L.exit_calc(share_kobo=0, exit_charge_bps=0, fee_bps=100)["net_payable_kobo"] == 0


def test_business_days_skip_weekends():
    fri = datetime(2026, 11, 27, 9, 0)           # a Friday
    assert L.business_days_after(fri, 3) == datetime(2026, 12, 2, 9, 0)


def test_terms_digest_changes_when_terms_change():
    a = L.terms_digest({"amount": 1, "exit": "x"})
    assert a == L.terms_digest({"exit": "x", "amount": 1}) and a != L.terms_digest({"amount": 2, "exit": "x"})


def test_reminder_days_scale_with_frequency():
    assert L.reminder_days("monthly") == (-3, -1, 0, 1, 3) and 0 in L.reminder_days("daily") and -3 not in L.reminder_days("daily")


# ── settings definitions ────────────────────────────────────────────────────────────────────────────
def test_every_pilot_default_matches_the_agreed_table():
    d = {x.key: x.default for x in DEFS}
    assert d["max_members"] == "50" and d["max_group_balance_kobo"] == "200000000" and d["first_withdrawal_wait_days"] == "7"
    assert d["beneficiary_wait_hours"] == "48" and d["daily_withdrawal_limit_kobo"] == "50000000" and d["max_pilot_groups"] == "10"
    assert d["director_threshold_kobo"] == "100000000" and d["withdrawal_fee_bps"] == "100" and d["grace_days_max"] == "7"
    assert d["unclaimed_funds_months"] == "12" and d["rotation_enabled"] == "false" and d["live_funds"] == "false"
    assert d["director_approval_mode"] == "threshold" and d["refund_destination"] == "bank" and d["fee_exempt_platform_error_refunds"] == "false"


def test_setting_validation():
    assert parse(BY_KEY["withdrawal_fee_bps"], "150") == "150"
    for key, bad in (("withdrawal_fee_bps", "-1"), ("withdrawal_fee_bps", "abc"), ("director_approval_mode", "maybe"), ("live_funds", "perhaps"), ("daily_limit_effective_on", "01/02/2026")):
        with pytest.raises(SettingError):
            parse(BY_KEY[key], bad)
    assert parse(BY_KEY["live_funds"], "on") == "true"

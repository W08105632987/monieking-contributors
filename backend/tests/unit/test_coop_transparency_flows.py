"""The cooperative transparency page: what counts as "contributed" and what counts as "withdrawn"."""
from datetime import datetime, timezone

from app.coop.insights import IN_TYPES, OUT_TYPES, flows_by_day

D1, D2, D3 = (datetime(2026, 12, d, 10, tzinfo=timezone.utc) for d in (1, 2, 3))


def row(at, ledger, etype, ref, delta):
    return (at, ledger, etype, ref, delta)


def test_the_reported_bug_a_rejected_withdrawal_does_not_appear_as_withdrawn():
    rows = [
        row(D1, "contribution", "withdrawal", "wdr:A", -500_000),             # ₦5,000 requested
        row(D1, "withdrawal_pending", "withdrawal_hold", "wdh:A", 500_000),
        row(D2, "withdrawal_pending", "withdrawal_paid", "wdp:A", -500_000),   # paid
        row(D2, "contribution", "withdrawal", "wdr:B", -500_000),              # ₦5,000 requested, then rejected
        row(D2, "withdrawal_pending", "withdrawal_released", "wdr-:B", -500_000),
        row(D3, "contribution", "withdrawal_returned", "wdb:B", 500_000),      # ... and given back
    ]
    flows = flows_by_day(rows)
    assert sum(v["out"] for v in flows.values()) == 500_000     # only the one that was paid
    assert sum(v["in"] for v in flows.values()) == 0            # the returned money is NOT new "contributed"


def test_a_pending_withdrawal_is_not_withdrawn_until_it_is_paid():
    flows = flows_by_day([row(D1, "contribution", "withdrawal", "wdr:A", -300_000), row(D1, "withdrawal_pending", "withdrawal_hold", "wdh:A", 300_000)])
    assert sum(v["out"] for v in flows.values()) == 0


def test_payments_in_count_and_so_do_instant_withdrawals_and_closures():
    flows = flows_by_day([
        row(D1, "contribution", "registration", "join:1", 1_000_000), row(D1, "contribution", "contribution", "contrib:1", 250_000),
        row(D2, "contribution", "withdrawal", "wd:9", -100_000),
        row(D3, "contribution", "closure_payout", "close:7", -400_000),
    ])
    assert sum(v["in"] for v in flows.values()) == 1_250_000
    assert sum(v["out"] for v in flows.values()) == 500_000


def test_loan_repayments_and_fees_are_neither():
    flows = flows_by_day([row(D1, "contribution", "loan_repayment", "repay:1", -200_000), row(D1, "contribution", "membership_fee", "fee:1", -50_000)])
    assert sum(v["in"] + v["out"] for v in flows.values()) == 0


def test_the_sql_filter_lists_every_type_the_classifier_reads():
    assert {"registration", "contribution"} <= set(IN_TYPES) and {"withdrawal", "closure_payout", "withdrawal_paid"} <= set(OUT_TYPES)

"""Contributed / Withdrawn / Available on a contribution card."""
from types import SimpleNamespace as W

from app.models.withdrawal import WithdrawalStatus as S
from app.services.card_figures import card_figures


def wd(amount, status):
    return W(requested_amount_kobo=amount, status=status)


def test_a_card_with_no_withdrawals():
    f = card_figures(1_500_000, [])
    assert (f["contributed_kobo"], f["withdrawn_kobo"], f["available_kobo"]) == (1_500_000, 0, 1_500_000)


def test_a_paid_withdrawal_stays_in_contributed_and_comes_off_available():
    # ₦15,000 was contributed, ₦5,000 was withdrawn and paid. The card's stored total is what is left on it: ₦10,000.
    f = card_figures(1_000_000, [wd(500_000, S.PAID)])
    assert f["contributed_kobo"] == 1_500_000
    assert f["withdrawn_kobo"] == 500_000
    assert f["available_kobo"] == 1_000_000
    assert f["available_kobo"] == f["contributed_kobo"] - f["withdrawn_kobo"]


def test_a_rejected_withdrawal_is_not_counted_anywhere():
    # ₦5,000 requested then rejected: the stored total was restored, so nothing changes.
    f = card_figures(1_500_000, [wd(500_000, S.REJECTED)])
    assert (f["contributed_kobo"], f["withdrawn_kobo"], f["available_kobo"]) == (1_500_000, 0, 1_500_000)


def test_a_pending_withdrawal_is_not_withdrawn_yet():
    # ₦2,000 asked for, not paid: still contributed, not withdrawn, still counted as available until it is paid.
    f = card_figures(1_300_000, [wd(200_000, S.PENDING)])
    assert (f["contributed_kobo"], f["withdrawn_kobo"], f["pending_withdrawal_kobo"], f["available_kobo"]) == (1_500_000, 0, 200_000, 1_500_000)


def test_the_mixed_case():
    # contributed 20,000. Paid 5,000, rejected 8,000, pending 2,000. Stored (still on the card) = 20,000 - 5,000 - 2,000 = 13,000.
    f = card_figures(1_300_000, [wd(500_000, S.PAID), wd(800_000, S.REJECTED), wd(200_000, S.PENDING)])
    assert f == {"contributed_kobo": 2_000_000, "withdrawn_kobo": 500_000, "pending_withdrawal_kobo": 200_000, "available_kobo": 1_500_000}

"""The three money figures on a contribution card, calculated one way everywhere.

`card.total_contributed_kobo` is NOT "everything ever contributed". The withdrawal flow takes the requested amount off it the moment a withdrawal is
requested, and puts it back if the withdrawal is rejected. So it always means "money still on the card". Showing it as "Contributed" and then
subtracting withdrawals again is what made these figures wrong. The figures people mean are:

  Contributed  everything paid onto the card, whether or not it has been withdrawn since
  Withdrawn    the total of withdrawals that were PAID (a rejected or still-pending request is not "withdrawn")
  Available    Contributed minus Withdrawn
"""
from __future__ import annotations

from app.models.withdrawal import WithdrawalStatus

RESERVED = (WithdrawalStatus.PENDING, WithdrawalStatus.CLAIMED)   # asked for and taken off the card, not paid out yet


def card_figures(stored_total_kobo: int, withdrawals) -> dict:
    """`stored_total_kobo` is card.total_contributed_kobo; `withdrawals` are that card's Withdrawal rows (any status)."""
    paid = sum(int(w.requested_amount_kobo) for w in withdrawals if w.status == WithdrawalStatus.PAID)
    pending = sum(int(w.requested_amount_kobo) for w in withdrawals if w.status in RESERVED)
    contributed = int(stored_total_kobo) + paid + pending      # rejected ones were already put back into the stored total
    return {"contributed_kobo": contributed, "withdrawn_kobo": paid, "pending_withdrawal_kobo": pending, "available_kobo": contributed - paid}

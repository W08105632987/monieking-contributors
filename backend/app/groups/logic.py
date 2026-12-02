"""Pure rules for MonieKing Groups. No database, no clock, no wallet: everything here is testable on its own.
All money is whole kobo."""
from __future__ import annotations

import calendar
import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Iterable

FREQUENCIES = ("daily", "weekly", "monthly")

# ── withdrawal life-cycle ──────────────────────────────────────────────────────────────────────────
STATUSES = ("pending_group_approval", "awaiting_monieking_approval", "approved", "claimed", "processing",
            "paid_awaiting_confirmation", "confirmed", "disputed", "rejected", "cancelled")
OPEN_STATUSES = ("pending_group_approval", "awaiting_monieking_approval", "approved", "claimed", "processing")  # money is reserved
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "pending_group_approval": ("awaiting_monieking_approval", "approved", "rejected", "cancelled"),
    "awaiting_monieking_approval": ("approved", "rejected", "cancelled"),
    "approved": ("claimed", "processing", "confirmed", "rejected", "cancelled"),   # confirmed: a wallet payout is paid and closed in one step
    "claimed": ("processing", "approved"),
    "processing": ("paid_awaiting_confirmation", "approved"),                       # approved again only after a reassignment-free release
    "paid_awaiting_confirmation": ("confirmed", "disputed"),
    "confirmed": ("disputed",),
    "disputed": ("confirmed", "approved"),                                           # dismissed, or the transfer failed and it can be claimed again
    "rejected": (),
    "cancelled": (),
}


def can_move(frm: str, to: str) -> bool:
    return to in TRANSITIONS.get(frm, ())


class AllocationError(ValueError):
    pass


# ── fees ───────────────────────────────────────────────────────────────────────────────────────────
def percent_of(amount: int, bps: int) -> int:
    """amount x bps/10000, rounded half up, in whole kobo."""
    if amount <= 0 or bps <= 0:
        return 0
    return (amount * bps + 5000) // 10000


def withdrawal_split(amount: int, bps: int, exempt: bool = False) -> dict:
    """Gross, charge and net. The charge is borne by the beneficiary: it is taken out of the gross."""
    fee = 0 if exempt else percent_of(amount, bps)
    fee = min(fee, amount)
    return {"gross_kobo": amount, "fee_bps": 0 if exempt else bps, "fee_kobo": fee, "net_kobo": amount - fee}


def contribution_charge(mode: str, amount: int, bps: int, flat: int) -> dict:
    """What leaves the wallet, what reaches the group, and the disclosed charge, which never joins group money."""
    fee = 0 if mode == "none" else percent_of(amount, bps) + max(flat, 0)
    if mode == "on_top":
        return {"fee_kobo": fee, "wallet_debit_kobo": amount + fee, "group_credit_kobo": amount}
    if mode == "inside":
        fee = min(fee, max(amount - 1, 0))
        return {"fee_kobo": fee, "wallet_debit_kobo": amount, "group_credit_kobo": amount - fee}
    return {"fee_kobo": 0, "wallet_debit_kobo": amount, "group_credit_kobo": amount}


# ── schedule ───────────────────────────────────────────────────────────────────────────────────────
def _add_months(d: date, months: int, anchor_day: int) -> date:
    m = d.month - 1 + months
    y, mo = d.year + m // 12, m % 12 + 1
    return date(y, mo, min(anchor_day, calendar.monthrange(y, mo)[1]))


def due_dates(start: date, frequency: str, n: int) -> list[date]:
    if frequency not in FREQUENCIES:
        raise ValueError("frequency must be daily, weekly or monthly")
    out = []
    for i in range(n):
        if frequency == "daily":
            out.append(start + timedelta(days=i))
        elif frequency == "weekly":
            out.append(start + timedelta(days=7 * i))
        else:
            out.append(_add_months(start, i, start.day))
    return out


def cycles_until(start: date, frequency: str, end: date) -> int:
    """How many due dates fall on or before `end` (the first is `start`)."""
    if end < start:
        return 0
    n = 0
    while True:
        if due_dates(start, frequency, n + 1)[-1] > end:
            return n
        n += 1
        if n > 800:
            return n


def expected_total(members: int, amount: int, cycles: int) -> int:
    return members * amount * cycles


def plan_warnings(*, members_now: int, member_limit: int, amount: int, cycles: int, target: int,
                  tolerance_pct: int, max_balance: int, min_amount: int) -> list[dict]:
    """Checks the figures a group agreed hang together. 'error' blocks activation, 'warning' must be acknowledged."""
    out: list[dict] = []
    if amount < min_amount:
        out.append({"code": "amount_too_small", "severity": "error", "message": f"The contribution is below the platform minimum of {naira(min_amount)}."})
    lo, hi = expected_total(max(members_now, 1), amount, cycles), expected_total(member_limit, amount, cycles)
    floor, ceil = lo * (100 - tolerance_pct) // 100, hi * (100 + tolerance_pct) // 100
    if target > ceil:
        out.append({"code": "target_unreachable", "severity": "warning",
                    "message": f"Even with all {member_limit} members paying every cycle the group collects about {naira(hi)}, below the {naira(target)} target."})
    elif target < floor:
        out.append({"code": "target_exceeded_early", "severity": "warning",
                    "message": f"With {max(members_now, 1)} member(s) paying every cycle the group collects about {naira(lo)}, well above the {naira(target)} target."})
    if max_balance and target > max_balance:
        out.append({"code": "target_above_pilot_cap", "severity": "warning",
                    "message": f"The target is above the {naira(max_balance)} a group may hold during the pilot. Payments that would go over are refused."})
    return out


def naira(kobo: int) -> str:
    return f"\u20a6{kobo / 100:,.2f}".replace(".00", "")


# ── approvals and limits ───────────────────────────────────────────────────────────────────────────
def directors_needed(*, mode: str, kind: str, amount: int, threshold: int, below: int, above: int, refund_n: int) -> int:
    """Director approvals the app must see before a request can be claimed. claim_only = none (claiming is the only director step)."""
    if mode == "claim_only":
        return 0
    if kind != "withdrawal":
        return refund_n
    return below if amount <= threshold else above


def needs_exception(already_today: int, amount: int, limit: int) -> bool:
    return limit > 0 and already_today + amount > limit


def business_days_after(start: datetime, n: int) -> datetime:
    d, left = start, n
    while left > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            left -= 1
    return d


# ── payments ───────────────────────────────────────────────────────────────────────────────────────
def allocate_payment(owing: Iterable[tuple[str, int]], amount: int, *, allow_partial: bool, allow_overpay: bool,
                     can_carry: bool = True) -> tuple[list[tuple[str, int]], int]:
    """Spend `amount` on the oldest obligations first. Returns (allocations, carried).
    Part payment only if the plan allows it; extra money is carried forward only if the plan allows it."""
    allocs: list[tuple[str, int]] = []
    left = amount
    for oid, rem in owing:
        if left <= 0:
            break
        if left >= rem:
            allocs.append((oid, rem))
            left -= rem
        else:
            if allow_partial:
                allocs.append((oid, left))
                left = 0
            break
    if left > 0 and not allocs and owing and not allow_partial:
        raise AllocationError("This group needs the full amount due for a cycle in one payment.")   # a part payment must not slip through as 'extra'
    if left > 0 and not (allow_overpay and can_carry):
        if not allocs:
            raise AllocationError("This group needs the full amount due for a cycle in one payment." if not allow_partial and owing
                                  else "There is nothing due to pay right now.")
        raise AllocationError("That amount does not match what is due. Pay the exact amount due." if not allow_overpay
                              else "Extra money cannot be carried forward for this member right now.")
    return allocs, left


def obligation_status(due: int, paid: int, today: date, grace_end: date) -> str:
    if paid >= due:
        return "paid"
    if today > grace_end:
        return "overdue"
    return "partial" if paid > 0 else "pending"


# ── sharing money fairly ───────────────────────────────────────────────────────────────────────────
def proportional_split(total: int, weights: dict) -> dict:
    """Share `total` in proportion to weights, in whole kobo, with nothing lost or invented (largest remainder)."""
    live = {k: w for k, w in weights.items() if w > 0}
    wsum = sum(live.values())
    if total <= 0 or wsum <= 0:
        return {k: 0 for k in weights}
    base = {k: total * w // wsum for k, w in live.items()}
    rem = total - sum(base.values())
    order = sorted(live, key=lambda k: ((total * live[k]) % wsum, live[k], str(k)), reverse=True)
    for k in order[:rem]:
        base[k] += 1
    return {k: base.get(k, 0) for k in weights}


def exit_calc(*, share_kobo: int, exit_charge_bps: int, fee_bps: int, fee_exempt: bool = False) -> dict:
    """A leaving member's money, step by step, for display BEFORE anything is approved.
    share = their proportion of what the group still holds; group exit charge stays with the group;
    the platform withdrawal charge is taken from what is paid out."""
    group_charge = min(percent_of(share_kobo, exit_charge_bps), share_kobo)
    gross = share_kobo - group_charge
    split = withdrawal_split(gross, fee_bps, fee_exempt) if gross > 0 else {"gross_kobo": 0, "fee_bps": fee_bps, "fee_kobo": 0, "net_kobo": 0}
    return {"share_kobo": share_kobo, "group_exit_charge_kobo": group_charge, "gross_kobo": gross,
            "platform_fee_bps": split["fee_bps"], "platform_fee_kobo": split["fee_kobo"], "net_payable_kobo": split["net_kobo"]}


# ── misc ───────────────────────────────────────────────────────────────────────────────────────────
def terms_digest(terms: dict) -> str:
    """A fingerprint of the exact terms a member saw and accepted."""
    return hashlib.sha256(json.dumps(terms, sort_keys=True, default=str).encode()).hexdigest()


def reminder_days(frequency: str) -> tuple[int, ...]:
    """Days relative to the due date (negative = before). Daily groups would be nagged to death by 3-day warnings."""
    return (0, 1) if frequency == "daily" else (-1, 0, 1) if frequency == "weekly" else (-3, -1, 0, 1, 3)


def mask_account(number: str) -> str:
    return ("*" * max(len(number) - 4, 0)) + number[-4:]


def money_ok(*values: int) -> bool:
    return all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in values)

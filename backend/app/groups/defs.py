"""Every rule management can change without a code change. Defaults here are the agreed PILOT settings.

Nothing in the money paths hardcodes a limit, a percentage or a price: it asks Rules. A change is written to
mg_setting_changes (old value, new value, reason, who, when), which the database will not let anyone edit.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Def:
    key: str
    section: str
    label: str
    kind: str                    # int | bool | str | enum | date
    default: str
    what: str                    # plain-language meaning, shown on the settings page
    min: int | None = None
    max: int | None = None
    choices: tuple[str, ...] = ()


NAIRA = 100
DEFS: list[Def] = [
    # ── rollout ──
    Def("groups_enabled", "Rollout", "MonieKing Groups switched on", "bool", "true", "Master switch. Off hides Groups from everyone."),
    Def("live_funds", "Rollout", "Use real money", "bool", "false",
        "OFF = test money only: no real wallet is touched and nothing enters the real money position. Groups made in test mode stay test groups."),
    Def("pilot_only", "Rollout", "Pilot only", "bool", "true", "When on, only people on the pilot list can create groups, and the number of groups is capped."),
    Def("max_pilot_groups", "Rollout", "Pilot groups allowed", "int", "10", "Most groups that may exist while the pilot is on.", 1, 100000),
    Def("test_clock_offset_days", "Testing", "Practice clock (days ahead)", "int", "0", "Practice tool only, moved from the Pilot tab. Ignored the moment real money is on.", 0, 3650),
    Def("rotation_enabled", "Rollout", "Rotational groups", "bool", "false", "Built but switched off. Enable only after pilot testing and board approval."),
    # ── group limits ──
    Def("max_members", "Group limits", "Most members in a group", "int", "50", "Pilot limit. Applies to every group.", 2, 1000),
    Def("free_max_members", "Group limits", "Most members, Free package", "int", "50", "Free packages cannot add members beyond this.", 2, 1000),
    Def("premium_max_members", "Group limits", "Most members, Premium package", "int", "50", "Premium packages cannot add members beyond this (and never beyond the platform limit).", 2, 1000),
    Def("max_group_balance_kobo", "Group limits", "Most money a group may hold", "int", str(2_000_000 * NAIRA), "Pilot limit in kobo. A payment that would go over is refused.", 0, 10**13),
    Def("min_contribution_kobo", "Group limits", "Smallest contribution amount", "int", str(100 * NAIRA), "A plan cannot ask for less than this per cycle (kobo).", 100, 10**9),
    Def("grace_days_max", "Group limits", "Longest grace period a group may set", "int", "7", "Days after the due date before a payment counts as overdue.", 0, 60),
    Def("target_tolerance_pct", "Group limits", "How far the target may differ from members x amount x cycles", "int", "10",
        "Beyond this the group is warned before activation.", 0, 100),
    Def("auto_pay_enabled", "Group limits", "Automatic payment available", "bool", "true", "Members can opt in. Always off until they switch it on."),
    # ── withdrawals ──
    Def("first_withdrawal_wait_days", "Withdrawals", "Wait before a group's first withdrawal", "int", "7", "Days after the group's first payment.", 0, 365),
    Def("beneficiary_wait_hours", "Withdrawals", "Wait after a bank account is added or changed", "int", "48", "Hours before the account can receive money.", 0, 720),
    Def("daily_withdrawal_limit_kobo", "Withdrawals", "Daily withdrawal limit", "int", str(500_000 * NAIRA), "Kobo. Above it a withdrawal waits for an approved exception. 0 = no limit.", 0, 10**13),
    Def("daily_limit_scope", "Withdrawals", "Daily limit applies to", "enum", "group", "One group at a time, or all groups together.", choices=("group", "platform")),
    Def("daily_limit_effective_on", "Withdrawals", "Daily limit in force from", "date", "", "Date (YYYY-MM-DD). Blank = already in force."),
    Def("exception_approver_roles", "Withdrawals", "Who may approve a limit exception", "str", "risk_officer,director",
        "Comma list from: risk_officer, finance_supervisor, director."),
    Def("split_guard_hours", "Withdrawals", "Block a second request to the same account within", "int", "24",
        "Hours. Stops one payout being split into several requests to dodge a limit.", 0, 720),
    Def("group_approvals_required", "Withdrawals", "Group officer approvals needed", "int", "2", "Besides the requester.", 1, 10),
    Def("min_officers", "Withdrawals", "Officers a group needs besides its admin", "int", "2", "A group cannot activate with fewer.", 2, 10),
    Def("director_approval_mode", "Withdrawals", "In-app director approval", "enum", "threshold",
        "threshold = one director up to the amount below, two above, then claim. claim_only = group approval then a director simply claims it.",
        choices=("threshold", "claim_only")),
    Def("director_threshold_kobo", "Withdrawals", "One-director limit", "int", str(1_000_000 * NAIRA), "Up to and including this amount: the directors-below number approve.", 0, 10**13),
    Def("directors_up_to_threshold", "Withdrawals", "Directors up to the limit", "int", "1", "", 1, 5),
    Def("directors_above_threshold", "Withdrawals", "Directors above the limit", "int", "2", "Must be separate people.", 1, 5),
    Def("refund_directors_required", "Withdrawals", "Directors for refunds, exits and closure payouts", "int", "1", "", 1, 5),
    Def("payer_not_app_approver", "Withdrawals", "The director who starts the bank transfer may not be an in-app approver", "bool", "false", ""),
    Def("block_claim_if_bank_short", "Withdrawals", "Block a claim when the expected bank balance cannot cover it", "bool", "true", ""),
    Def("refund_destination", "Withdrawals", "Where refunds, exit and closure payments go", "enum", "bank",
        "bank = paid by bank transfer. wallet = credited to the member's wallet (then money must be moved back into Monnify). member_choice = the member picks.",
        choices=("bank", "wallet", "member_choice")),
    # ── fees ──
    Def("withdrawal_fee_bps", "Fees", "Withdrawal charge", "int", "100", "In hundredths of a percent: 100 = 1%. Borne by the beneficiary.", 0, 2000),
    Def("fee_exempt_platform_error_refunds", "Fees", "No charge on refunds caused by a platform error", "bool", "false",
        "Off = the charge applies to every withdrawal without exception. On = refunds marked platform_error, duplicate_payment or cap_overflow are free."),
    Def("contribution_fee_mode", "Fees", "Charge on contributions", "enum", "none", "none | on_top (added to what the member pays) | inside (taken out of it).", choices=("none", "on_top", "inside")),
    Def("contribution_fee_bps", "Fees", "Contribution charge, percent", "int", "0", "Hundredths of a percent.", 0, 2000),
    Def("contribution_fee_flat_kobo", "Fees", "Contribution charge, flat", "int", "0", "Kobo added to the percentage.", 0, 10**8),
    Def("premium_annual_price_kobo", "Fees", "Premium annual price", "int", "0", "Kobo. 0 = Premium is not on sale yet.", 0, 10**11),
    # ── exits, freezes, finance ──
    Def("unclaimed_funds_months", "Operations", "Unclaimed funds flagged after", "int", "12", "Months. Only flagged for review: nothing is ever taken automatically.", 1, 120),
    Def("freeze_investigation_business_days", "Operations", "Investigation target after a freeze", "int", "3", "Business days.", 1, 60),
    Def("adjustment_significant_kobo", "Operations", "Adjustment needing a second approval", "int", str(50_000 * NAIRA), "Kobo. At or above it a second person must approve.", 0, 10**12),
    Def("plan_change_approvals", "Operations", "Officer approvals for a plan change", "int", "2", "Besides the person proposing.", 1, 10),
    Def("invite_expiry_hours", "Operations", "Invite link lifetime", "int", "72", "Hours.", 1, 720),
    Def("sweep_reminder_hours", "Operations", "Remind finance to move money to the bank every", "int", "24", "Hours. Management decides how often money is moved.", 1, 720),
    Def("step_up_required", "Security", "Confirm money actions with PIN, password or fingerprint", "bool", "true", ""),
]

BY_KEY: dict[str, Def] = {d.key: d for d in DEFS}


class SettingError(Exception):
    pass


def parse(d: Def, raw) -> str:
    """Validate a value against its definition and return the string stored."""
    s = str(raw).strip() if raw is not None else ""
    if d.kind == "bool":
        if s.lower() not in ("true", "false", "1", "0", "yes", "no", "on", "off"):
            raise SettingError(f"{d.label}: choose on or off")
        return "true" if s.lower() in ("true", "1", "yes", "on") else "false"
    if d.kind == "int":
        try:
            n = int(s)
        except ValueError:
            raise SettingError(f"{d.label}: enter a whole number")
        if d.min is not None and n < d.min:
            raise SettingError(f"{d.label}: cannot be below {d.min}")
        if d.max is not None and n > d.max:
            raise SettingError(f"{d.label}: cannot be above {d.max}")
        return str(n)
    if d.kind == "enum":
        if s not in d.choices:
            raise SettingError(f"{d.label}: choose one of {', '.join(d.choices)}")
        return s
    if d.kind == "date":
        if s:
            from datetime import date
            try:
                date.fromisoformat(s)
            except ValueError:
                raise SettingError(f"{d.label}: use the form YYYY-MM-DD")
        return s
    return s


def typed(d: Def, stored: str):
    if d.kind == "bool":
        return stored == "true"
    if d.kind == "int":
        return int(stored)
    return stored

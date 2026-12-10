"""The director's to-do list: everything across MonieKing that is waiting for THIS director and has not been dealt with.

One function, `build(db, director)`, asks every area of the app one small question. Each question runs inside its own savepoint, so if one
area ever fails (a missing table on a half-migrated database, say) the rest of the list still loads and the broken area is simply left out.

An item is something a director can DO about it right now. Things the person has already done (a vote already cast, a request they claimed
and have not yet paid are different: that one IS theirs) and things they are not allowed to do (a director who belongs to a group cannot approve
its withdrawals) are left out. The moment the action is done, the next refresh no longer returns the item.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserRole

log = logging.getLogger(__name__)

# urgency: "high" needs attention first, "medium" today, "low" housekeeping
GROUPS = {"money": "Money to move", "approvals": "Waiting for your vote", "cooperative": "Cooperative", "groups": "MonieKing Groups",
          "people": "Customers & staff", "system": "System", "setup": "Set-up"}


class _Collector:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, key: str, group: str, title: str, detail: str, count: int, href: str, urgency: str = "medium", oldest=None, tab: str | None = None) -> None:
        if count <= 0:
            return
        self.items.append({"key": key, "group": group, "group_label": GROUPS[group], "title": title, "detail": detail, "count": int(count), "href": href + (f"?tab={tab}" if tab else ""),
                           "urgency": urgency, "oldest_at": oldest.isoformat() if oldest else None})


async def _safe(db: AsyncSession, name: str, fn) -> None:
    try:
        async with db.begin_nested():
            await fn()
    except Exception as e:  # one broken area must never hide the others
        log.warning("director todo: %s skipped (%s)", name, str(e)[:200])


def _n(v) -> int:
    return int(v or 0)


async def _count_and_oldest(db: AsyncSession, model, *where, age_col=None):
    col = age_col if age_col is not None else model.created_at
    row = (await db.execute(select(func.count(), func.min(col)).select_from(model).where(*where))).one()
    return _n(row[0]), row[1]


async def build(db: AsyncSession, director: User) -> dict:
    c = _Collector()
    me = director.id

    # ── money to move ───────────────────────────────────────────────────────────────────────────
    async def wallet_withdrawals() -> None:
        from app.models.withdrawal import Withdrawal, WithdrawalStatus
        n, old = await _count_and_oldest(db, Withdrawal, Withdrawal.status == WithdrawalStatus.PENDING, age_col=Withdrawal.requested_at)
        c.add("wallet_withdrawals", "money", "Customer withdrawals to claim", "Customers are waiting to be paid. Claim one, pay it, then mark it paid.", n, "/director/withdrawals", "high", old)
        mine, old = await _count_and_oldest(db, Withdrawal, Withdrawal.status == WithdrawalStatus.CLAIMED, Withdrawal.claimed_by_director_id == me, age_col=Withdrawal.requested_at)
        c.add("wallet_withdrawals_mine", "money", "Withdrawals you claimed: mark them paid", "You took these and they are not marked paid yet.", mine, "/director/withdrawals", "high", old)

    async def officer_payouts() -> None:
        from app.models.officer_earnings import OfficerPayout
        n, old = await _count_and_oldest(db, OfficerPayout, OfficerPayout.status == "pending", age_col=OfficerPayout.requested_at)
        c.add("officer_payouts", "money", "Officer payout requests", "Affiliated officers asked to be paid their earnings.", n, "/director/officer-payouts", "high", old)

    async def worker_payouts() -> None:
        from app.models.service_worker_withdrawal import ServiceWorkerWithdrawal, SWWithdrawalStatus
        n, old = await _count_and_oldest(db, ServiceWorkerWithdrawal, ServiceWorkerWithdrawal.status == SWWithdrawalStatus.PENDING)
        c.add("worker_payouts", "money", "Service worker payout requests", "Workers asked to withdraw what they earned.", n, "/director/service-workers", "high", old)

    async def airtime_cash() -> None:
        from app.models.airtime_cash import AirtimeCashRequest
        n, old = await _count_and_oldest(db, AirtimeCashRequest, AirtimeCashRequest.status == "pending_review")
        c.add("airtime_cash", "money", "Airtime-to-cash requests to review", "A customer sent airtime and is waiting for your decision.", n, "/director/bills-center", "medium", old)

    async def bills() -> None:
        from app.models.bill_payment import BillPaymentRequest, BillPaymentStatus
        n, old = await _count_and_oldest(db, BillPaymentRequest, BillPaymentRequest.status == BillPaymentStatus.PENDING, BillPaymentRequest.needs_review_at.isnot(None), age_col=BillPaymentRequest.needs_review_at)
        c.add("bills_review", "money", "Bill payments flagged for review", "Paid by the customer but stuck pending too long. Check, then complete or refund.", n, "/director/bills-center", "high", old)

    # ── cooperative ─────────────────────────────────────────────────────────────────────────────
    async def coop() -> None:
        from app.coop import service as coop_service, settings_store as coop_settings
        from app.coop.models import (CoopCase, CoopDividendRun, CoopLoan, CoopLoanApproval, CoopRequest, CoopRequestVote, CoopSettingChange,
                                     CoopSettingChangeApproval, CoopWithdrawal)
        rules = await coop_settings.load_rules(db)
        can_send = rules.get("payout_executor") == "any_director" or str(me) == rules.get("treasurer_user_id")
        voted_loans = select(CoopLoanApproval.loan_id).where(CoopLoanApproval.director_id == me)
        n, old = await _count_and_oldest(db, CoopLoan, CoopLoan.status == "awaiting_approval", CoopLoan.id.notin_(voted_loans))
        c.add("coop_loans_vote", "approvals", "Cooperative loans to approve", "A member applied for a loan. Your vote has not been cast.", n, "/director/coop", "high", old, "approvals")
        voted_req = select(CoopRequestVote.request_id).where(CoopRequestVote.director_id == me)
        n, old = await _count_and_oldest(db, CoopRequest, CoopRequest.status == "pending", CoopRequest.id.notin_(voted_req))
        c.add("coop_requests_vote", "approvals", "Cooperative requests to vote on", "Write-offs, waivers, reversals and similar need your vote.", n, "/director/coop", "high", old, "approvals")
        voted_chg = select(CoopSettingChangeApproval.change_id).where(CoopSettingChangeApproval.director_id == me)
        n, old = await _count_and_oldest(db, CoopSettingChange, CoopSettingChange.status == "pending", CoopSettingChange.id.notin_(voted_chg))
        c.add("coop_settings_vote", "approvals", "Cooperative rule changes to vote on", "A director proposed a change to a cooperative rule.", n, "/director/coop", "medium", old)
        if can_send:
            n, old = await _count_and_oldest(db, CoopLoan, CoopLoan.status == "awaiting_payout")
            c.add("coop_loan_payouts", "money", "Approved loans to pay out", "The loan is approved and accepted. Send the money and record the evidence.", n, "/director/coop", "high", old, "payouts")
            n, old = await _count_and_oldest(db, CoopWithdrawal, CoopWithdrawal.status == "pending")
            c.add("coop_withdrawals", "money", "Cooperative withdrawals to pay", "Members asked to take money out of their cooperative balance.", n, "/director/coop", "high", old, "payouts")
        n, old = await _count_and_oldest(db, CoopCase, CoopCase.status != "closed")
        c.add("coop_cases", "cooperative", "Open recovery cases and complaints", "Someone needs an answer or a next step.", n, "/director/coop", "medium", old)
        n, old = await _count_and_oldest(db, CoopDividendRun, CoopDividendRun.status.in_(("prepared", "reconciled")))
        c.add("coop_dividend", "cooperative", "Year-end dividend run is not finished", "Reconcile it, approve it, then pay it.", n, "/director/coop", "medium", old)
        repaying = (await db.execute(select(CoopLoan).where(CoopLoan.status == "repaying"))).scalars().all()
        overdue = [l for l in repaying if coop_service.position(l, rules.today())["overdue"]]
        c.add("coop_overdue", "cooperative", "Cooperative loans that are overdue", "Follow up with the borrower or the guarantors.", len(overdue), "/director/coop", "medium")
        if rules.get("payout_executor") == "treasurer" and not rules.get("treasurer_user_id"):
            c.add("coop_no_treasurer", "setup", "Nobody has the Treasurer duty", "Loan payouts are set to go through the treasurer, so nobody can send them. Name one on the Roles page.", 1, "/director/coop", "medium")

    # ── MonieKing Groups ────────────────────────────────────────────────────────────────────────
    async def groups() -> None:
        from app.groups import staff as gstaff
        from app.groups.models import (MgAdjustment, MgBeneficiary, MgDispute, MgFlag, MgLimitException, MgMember, MgStaffRole, MgSweep, MgWithdrawal,
                                       MgWithdrawalApproval)
        from app.groups.settings_store import load_rules
        rules = await load_rules(db)
        if not rules.get("groups_enabled"):
            return
        my_groups = {g for (g,) in (await db.execute(select(MgMember.group_id).where(MgMember.user_id == me, MgMember.status.in_(("active", "suspended"))))).all()}
        wds = (await db.execute(select(MgWithdrawal).where(MgWithdrawal.status.in_(("awaiting_monieking_approval", "approved", "processing"))))).scalars().all()
        voted = {(w_id, rnd) for w_id, rnd in (await db.execute(select(MgWithdrawalApproval.withdrawal_id, MgWithdrawalApproval.round)
                                                             .where(MgWithdrawalApproval.approver_id == me, MgWithdrawalApproval.stage == "director"))).all()}
        approve = [w for w in wds if w.status == "awaiting_monieking_approval" and w.group_id not in my_groups and (w.id, w.round) not in voted and w.exception_status not in ("pending", "rejected")]
        claim = [w for w in wds if w.status == "approved" and w.destination == "bank" and w.claimed_by is None and w.group_id not in my_groups and w.exception_status not in ("pending", "rejected")]
        wallet = [w for w in wds if w.status == "approved" and w.destination == "wallet" and w.group_id not in my_groups and w.exception_status not in ("pending", "rejected")]
        mine = [w for w in wds if w.status == "processing" and w.claimed_by == me]
        oldest = lambda L: min((w.created_at for w in L), default=None)
        c.add("groups_approve", "approvals", "Group withdrawals waiting for director approval", "The group's officers approved them. They need a director.", len(approve), "/director/groups", "high", oldest(approve), "queue")
        c.add("groups_claim", "money", "Approved group withdrawals to claim", "Claim one to take responsibility for paying it by bank.", len(claim), "/director/groups", "high", oldest(claim), "queue")
        c.add("groups_wallet", "money", "Group payouts to credit to a wallet", "Approved refunds and shares the member chose to receive in their wallet.", len(wallet), "/director/groups", "high", oldest(wallet), "queue")
        c.add("groups_record_paid", "money", "Group payments you claimed: record them", "You claimed these. Once the bank transfer is done, record the reference and receipt.", len(mine), "/director/groups", "high", oldest(mine), "queue")

        allowed = set(rules.exception_roles())
        can_exception = ("director" in allowed) or bool(await gstaff.staff_roles(db, me) & allowed)
        if can_exception:
            exc = (await db.execute(select(MgLimitException, MgWithdrawal.requested_by).join(MgWithdrawal, MgWithdrawal.id == MgLimitException.withdrawal_id)
                                    .where(MgLimitException.status == "pending"))).all()
            ex = [e for e, req in exc if req != me]
            c.add("groups_exceptions", "approvals", "Daily-limit exceptions to decide", "A withdrawal is above the daily limit and is stuck until someone decides.", len(ex), "/director/groups", "high", min((e.created_at for e in ex), default=None), "queue")
        n, old = await _count_and_oldest(db, MgDispute, MgDispute.status == "open")
        c.add("groups_disputes", "groups", "Groups payments disputed", "A group says the money did not arrive or the receipt is wrong.", n, "/director/groups", "high", old, "queue")
        pend = (await db.execute(select(MgBeneficiary).where(MgBeneficiary.status.in_(("pending_review", "pending_second_approval"))))).scalars().all()
        mine_ok = [b for b in pend if not (b.status == "pending_second_approval" and b.verified_by == me)]
        c.add("groups_accounts", "groups", "Payout bank accounts to verify", "No withdrawal or payout can use an account until it is verified.", len(mine_ok), "/director/groups", "medium", min((b.created_at for b in mine_ok), default=None), "queue")
        sw = [s for s in (await db.execute(select(MgSweep).where(MgSweep.status == "in_transit"))).scalars().all() if s.recorded_by != me]
        c.add("groups_sweeps", "groups", "Money transfers to confirm", "Finance moved money between Monnify and the bank. A different person must confirm it arrived.", len(sw), "/director/groups", "high", min((s.created_at for s in sw), default=None), "money")
        adj = [a for a in (await db.execute(select(MgAdjustment).where(MgAdjustment.status == "pending"))).scalars().all() if a.created_by != me]
        c.add("groups_adjustments", "groups", "Groups corrections to approve", "A correction to a group's money needs a second person.", len(adj), "/director/groups", "medium", min((a.created_at for a in adj), default=None), "queue")
        n, old = await _count_and_oldest(db, MgFlag, MgFlag.status == "open")
        c.add("groups_flags", "groups", "Groups warnings to review", "The system raised a flag (a difference, an unclaimed balance, a dispute).", n, "/director/groups", "medium", old, "queue")
        if not (await db.execute(select(func.count()).select_from(MgStaffRole).where(MgStaffRole.role == "finance_officer"))).scalar_one():
            c.add("groups_no_finance_officer", "setup", "Nobody holds the Finance Officer role", "Without one, nobody can record the Monnify-to-bank transfer, so live group payouts cannot be claimed.", 1, "/director/staff", "medium")

    # ── customers & staff ───────────────────────────────────────────────────────────────────────
    async def disputes() -> None:
        from app.models.dispute import Dispute, DisputeStatus
        n, old = await _count_and_oldest(db, Dispute, Dispute.status != DisputeStatus.RESOLVED, or_(Dispute.assigned_to.is_(None), Dispute.assigned_to == me))
        c.add("disputes", "people", "Customer disputes", "Unclaimed, escalated or yours. A director's answer is final.", n, "/director/disputes", "high", old)

    async def officers() -> None:
        n = _n((await db.execute(select(func.count()).select_from(User).where(User.role == UserRole.OFFICER, User.officer_type.is_(None)))).scalar_one())
        c.add("officers_unclassified", "people", "Officers not set as salary or affiliated", "Choose a type for each so pay and screens work correctly.", n, "/director/staff", "medium")

    async def alerts() -> None:
        from app.models.system_alert import SystemAlert
        crit, old = await _count_and_oldest(db, SystemAlert, SystemAlert.status != "resolved", SystemAlert.severity == "critical", age_col=SystemAlert.created_at)
        c.add("alerts_critical", "system", "Critical system alerts", "Something important is broken. Open it, act, then resolve it.", crit, "/director/alerts", "high", old)
        other = _n((await db.execute(select(func.count()).select_from(SystemAlert).where(SystemAlert.status == "open", SystemAlert.severity != "critical"))).scalar_one())
        c.add("alerts_open", "system", "System alerts not yet acknowledged", "Look at them and acknowledge or resolve.", other, "/director/alerts", "medium")

    for name, fn in (("wallet withdrawals", wallet_withdrawals), ("officer payouts", officer_payouts), ("worker payouts", worker_payouts), ("airtime to cash", airtime_cash),
                     ("bills", bills), ("cooperative", coop), ("groups", groups), ("disputes", disputes), ("officers", officers), ("alerts", alerts)):
        await _safe(db, name, fn)

    order = {"high": 0, "medium": 1, "low": 2}
    c.items.sort(key=lambda i: (order[i["urgency"]], i["oldest_at"] or "9999"))
    return {"items": c.items, "total": sum(i["count"] for i in c.items), "urgent": sum(i["count"] for i in c.items if i["urgency"] == "high"),
            "generated_at": datetime.now(timezone.utc).isoformat()}


# ── badges: who holds which duty ───────────────────────────────────────────────────────────────────
GROUP_ROLE_LABELS = {"finance_officer": "Finance Officer", "finance_supervisor": "Finance Supervisor", "accountant": "Accountant", "risk_officer": "Risk Officer"}


async def duties(db: AsyncSession) -> dict:
    """For every director: the duties they hold in the Cooperative and in MonieKing Groups, so each can wear a badge for it."""
    from app.groups.models import MgStaffRole
    directors = (await db.execute(select(User).where(User.role == UserRole.DIRECTOR))).scalars().all()
    out: dict[str, list[dict]] = {str(u.id): [] for u in directors}
    names = {u.id: u.full_name for u in directors}
    try:
        from app.coop import settings_store as coop_settings
        rules = await coop_settings.load_rules(db)
        for key, label in (("treasurer_user_id", "Treasurer"), ("accountant_user_id", "Accountant")):
            uid = rules.get(key)
            if uid and uid in out:
                out[uid].append({"key": f"coop_{key}", "label": label, "area": "Cooperative", "granted_by": None, "granted_at": None})
        for uid in [x for x in (rules.get("final_release_directors") or "").split(",") if x]:
            if uid in out:
                out[uid].append({"key": "coop_final_release", "label": "Final repayment confirmer", "area": "Cooperative", "granted_by": None, "granted_at": None})
    except Exception as e:
        log.warning("director duties: cooperative roles skipped (%s)", str(e)[:200])
    for r in (await db.execute(select(MgStaffRole))).scalars().all():
        if str(r.user_id) in out:
            out[str(r.user_id)].append({"key": f"groups_{r.role}", "label": GROUP_ROLE_LABELS.get(r.role, r.role), "area": "Groups", "granted_by": names.get(r.granted_by) if r.granted_by else None,
                                        "granted_at": r.created_at.isoformat() if r.created_at else None})
    return {"duties": out}

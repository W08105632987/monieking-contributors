"""ORM models for MonieKing Groups. Source of truth for the DDL: supabase/migrations/078_monieking_groups.sql"""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _now():
    return datetime.now(timezone.utc)


def _id():
    return uuid.uuid4()


def _uuid_pk():
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=_id)


def _fk(table: str, nullable: bool = False, ondelete: str | None = None):
    return mapped_column(UUID(as_uuid=True), ForeignKey(f"{table}.id", ondelete=ondelete) if ondelete else ForeignKey(f"{table}.id"), nullable=nullable)


def _ts(default=True, nullable=False):
    return mapped_column(DateTime(timezone=True), default=_now if default else None, nullable=nullable)


class MgStaffRole(Base):
    __tablename__ = "mg_staff_roles"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(24), primary_key=True)
    granted_by: Mapped[uuid.UUID | None] = _fk("users", True, "SET NULL")
    created_at: Mapped[datetime] = _ts()


class MgPilotUser(Base):
    __tablename__ = "mg_pilot_users"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    added_by: Mapped[uuid.UUID | None] = _fk("users", True, "SET NULL")
    created_at: Mapped[datetime] = _ts()


class MgSetting(Base):
    __tablename__ = "mg_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = _ts()
    updated_by: Mapped[uuid.UUID | None] = _fk("users", True, "SET NULL")


class MgSettingChange(Base):
    __tablename__ = "mg_setting_changes"
    id: Mapped[uuid.UUID] = _uuid_pk()
    key: Mapped[str] = mapped_column(String(80), nullable=False)
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    effective_on: Mapped[date | None] = mapped_column(Date)
    changed_by: Mapped[uuid.UUID | None] = _fk("users", True, "SET NULL")
    created_at: Mapped[datetime] = _ts()


class MgGroup(Base):
    __tablename__ = "mg_groups"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_no: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    purpose: Mapped[str | None] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="community")
    group_type: Mapped[str] = mapped_column(String(12), nullable=False, default="target")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    tier: Mapped[str] = mapped_column(String(10), nullable=False, default="free")
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    creator_id: Mapped[uuid.UUID] = _fk("users")
    member_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    amount_visibility: Mapped[str] = mapped_column(String(10), nullable=False, default="officers")
    exit_policy_text: Mapped[str | None] = mapped_column(Text)
    exit_charge_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    terms_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    activated_at: Mapped[datetime | None] = _ts(False, True)
    first_contribution_at: Mapped[datetime | None] = _ts(False, True)
    closed_at: Mapped[datetime | None] = _ts(False, True)
    created_at: Mapped[datetime] = _ts()


class MgMember(Base):
    __tablename__ = "mg_members"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    user_id: Mapped[uuid.UUID] = _fk("users")
    role: Mapped[str] = mapped_column(String(10), nullable=False, default="member")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    credit_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    auto_pay: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    joined_at: Mapped[datetime] = _ts()
    left_at: Mapped[datetime | None] = _ts(False, True)


class MgInvite(Base):
    __tablename__ = "mg_invites"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    invitee_user_id: Mapped[uuid.UUID | None] = _fk("users", True, "CASCADE")
    invitee_phone: Mapped[str | None] = mapped_column(String(20))
    created_by: Mapped[uuid.UUID] = _fk("users")
    expires_at: Mapped[datetime] = _ts(False)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revoked_at: Mapped[datetime | None] = _ts(False, True)
    created_at: Mapped[datetime] = _ts()


class MgTermsAcceptance(Base):
    __tablename__ = "mg_terms_acceptances"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    user_id: Mapped[uuid.UUID] = _fk("users")
    terms_version: Mapped[int] = mapped_column(Integer, nullable=False)
    terms_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    accepted_at: Mapped[datetime] = _ts()


class MgPlan(Base):
    __tablename__ = "mg_plans"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    frequency: Mapped[str] = mapped_column(String(8), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    cycles_count: Mapped[int] = mapped_column(Integer, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    grace_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    allow_partial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allow_overpay: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[uuid.UUID] = _fk("users")
    activated_at: Mapped[datetime | None] = _ts(False, True)
    created_at: Mapped[datetime] = _ts()


class MgPlanChange(Base):
    __tablename__ = "mg_plan_changes"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    plan_id: Mapped[uuid.UUID] = _fk("mg_plans", False, "CASCADE")
    proposed_by: Mapped[uuid.UUID] = _fk("users")
    proposal: Mapped[dict] = mapped_column(JSONB, nullable=False)
    effective_cycle_no: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    created_at: Mapped[datetime] = _ts()
    decided_at: Mapped[datetime | None] = _ts(False, True)


class MgPlanChangeApproval(Base):
    __tablename__ = "mg_plan_change_approvals"
    change_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("mg_plan_changes.id", ondelete="CASCADE"), primary_key=True)
    approver_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = _ts()


class MgCycle(Base):
    __tablename__ = "mg_cycles"
    id: Mapped[uuid.UUID] = _uuid_pk()
    plan_id: Mapped[uuid.UUID] = _fk("mg_plans", False, "CASCADE")
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    cycle_no: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    grace_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)


class MgObligation(Base):
    __tablename__ = "mg_obligations"
    id: Mapped[uuid.UUID] = _uuid_pk()
    cycle_id: Mapped[uuid.UUID] = _fk("mg_cycles", False, "CASCADE")
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    member_id: Mapped[uuid.UUID] = _fk("mg_members", False, "CASCADE")
    user_id: Mapped[uuid.UUID] = _fk("users")
    due_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    paid_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    created_at: Mapped[datetime] = _ts()


class MgPayment(Base):
    __tablename__ = "mg_payments"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups")
    member_id: Mapped[uuid.UUID] = _fk("mg_members")
    user_id: Mapped[uuid.UUID] = _fk("users")
    plan_id: Mapped[uuid.UUID | None] = _fk("mg_plans", True)
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fee_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    wallet_debit_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    applied_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    carried_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="completed")
    reference: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(120))
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = _ts()


class MgPaymentAllocation(Base):
    __tablename__ = "mg_payment_allocations"
    payment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("mg_payments.id", ondelete="CASCADE"), primary_key=True)
    obligation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("mg_obligations.id", ondelete="CASCADE"), primary_key=True)
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)


class MgJournal(Base):
    __tablename__ = "mg_journal"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    group_id: Mapped[uuid.UUID] = _fk("mg_groups")
    member_user_id: Mapped[uuid.UUID | None] = _fk("users", True)
    entry_type: Mapped[str] = mapped_column(String(24), nullable=False)
    delta_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reference: Mapped[str] = mapped_column(String(100), nullable=False)
    payment_id: Mapped[uuid.UUID | None] = _fk("mg_payments", True)
    withdrawal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reverses_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("mg_journal.id"))
    note: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = _fk("users", True)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    effective_at: Mapped[datetime] = _ts()
    created_at: Mapped[datetime] = _ts()


class MgAdjustment(Base):
    __tablename__ = "mg_adjustments"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups")
    member_user_id: Mapped[uuid.UUID | None] = _fk("users", True)
    delta_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    significant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    created_by: Mapped[uuid.UUID] = _fk("users")
    decided_by: Mapped[uuid.UUID | None] = _fk("users", True)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    journal_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("mg_journal.id"))
    created_at: Mapped[datetime] = _ts()
    decided_at: Mapped[datetime | None] = _ts(False, True)


class MgBeneficiary(Base):
    __tablename__ = "mg_beneficiaries"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    owner_user_id: Mapped[uuid.UUID | None] = _fk("users", True)
    bank_code: Mapped[str] = mapped_column(String(12), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_number: Mapped[str] = mapped_column(String(20), nullable=False)
    account_name: Mapped[str] = mapped_column(String(200), nullable=False)
    name_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_review")
    usable_after: Mapped[datetime | None] = _ts(False, True)
    documents: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    submitted_by: Mapped[uuid.UUID] = _fk("users")
    verified_by: Mapped[uuid.UUID | None] = _fk("users", True)
    second_approved_by: Mapped[uuid.UUID | None] = _fk("users", True)
    review_note: Mapped[str | None] = mapped_column(Text)
    replaces_id: Mapped[uuid.UUID | None] = _fk("mg_beneficiaries", True)
    created_at: Mapped[datetime] = _ts()


class MgWithdrawal(Base):
    __tablename__ = "mg_withdrawals"
    id: Mapped[uuid.UUID] = _uuid_pk()
    ref_no: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    group_id: Mapped[uuid.UUID] = _fk("mg_groups")
    kind: Mapped[str] = mapped_column(String(12), nullable=False, default="withdrawal")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_group_approval")
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fee_bps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fee_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    net_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(String(300), nullable=False)
    destination: Mapped[str] = mapped_column(String(8), nullable=False, default="bank")
    beneficiary_id: Mapped[uuid.UUID | None] = _fk("mg_beneficiaries", True)
    member_user_id: Mapped[uuid.UUID | None] = _fk("users", True)
    reason_code: Mapped[str | None] = mapped_column(String(30))
    calc: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    supporting: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    requested_by: Mapped[uuid.UUID] = _fk("users")
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    group_approvals_required: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    directors_required: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    exception_status: Mapped[str] = mapped_column(String(10), nullable=False, default="none")
    claimed_by: Mapped[uuid.UUID | None] = _fk("users", True)
    claimed_at: Mapped[datetime | None] = _ts(False, True)
    transfer_initiator_id: Mapped[uuid.UUID | None] = _fk("users", True)
    transfer_approver_id: Mapped[uuid.UUID | None] = _fk("users", True)
    marked_paid_by: Mapped[uuid.UUID | None] = _fk("users", True)
    paid_at: Mapped[datetime | None] = _ts(False, True)
    bank_reference: Mapped[str | None] = mapped_column(String(120))
    payment_details: Mapped[str | None] = mapped_column(Text)
    proof_ref: Mapped[str | None] = mapped_column(Text)
    confirmed_by: Mapped[uuid.UUID | None] = _fk("users", True)
    confirmed_at: Mapped[datetime | None] = _ts(False, True)
    closed_reason: Mapped[str | None] = mapped_column(Text)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class MgWithdrawalApproval(Base):
    __tablename__ = "mg_withdrawal_approvals"
    id: Mapped[uuid.UUID] = _uuid_pk()
    withdrawal_id: Mapped[uuid.UUID] = _fk("mg_withdrawals", False, "CASCADE")
    stage: Mapped[str] = mapped_column(String(8), nullable=False)
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    approver_id: Mapped[uuid.UUID] = _fk("users")
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class MgWithdrawalEvent(Base):
    __tablename__ = "mg_withdrawal_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    withdrawal_id: Mapped[uuid.UUID] = _fk("mg_withdrawals", False, "CASCADE")
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = _fk("users", True)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = _ts()


class MgReassignment(Base):
    __tablename__ = "mg_reassignments"
    id: Mapped[uuid.UUID] = _uuid_pk()
    withdrawal_id: Mapped[uuid.UUID] = _fk("mg_withdrawals", False, "CASCADE")
    from_user_id: Mapped[uuid.UUID] = _fk("users")
    to_user_id: Mapped[uuid.UUID] = _fk("users")
    authorized_by: Mapped[uuid.UUID] = _fk("users")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _ts()


class MgLimitException(Base):
    __tablename__ = "mg_limit_exceptions"
    id: Mapped[uuid.UUID] = _uuid_pk()
    withdrawal_id: Mapped[uuid.UUID] = _fk("mg_withdrawals", False, "CASCADE")
    limit_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="daily_limit")
    limit_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_requested_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    decided_by: Mapped[uuid.UUID | None] = _fk("users", True)
    decided_at: Mapped[datetime | None] = _ts(False, True)
    decision_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class MgDispute(Base):
    __tablename__ = "mg_disputes"
    id: Mapped[uuid.UUID] = _uuid_pk()
    withdrawal_id: Mapped[uuid.UUID] = _fk("mg_withdrawals", False, "CASCADE")
    raised_by: Mapped[uuid.UUID] = _fk("users")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open")
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[uuid.UUID | None] = _fk("users", True)
    resolved_at: Mapped[datetime | None] = _ts(False, True)
    created_at: Mapped[datetime] = _ts()


class MgFreeze(Base):
    __tablename__ = "mg_freezes"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    scope: Mapped[str] = mapped_column(String(12), nullable=False, default="withdrawals")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str | None] = mapped_column(Text)
    actions_taken: Mapped[str | None] = mapped_column(Text)
    started_by: Mapped[uuid.UUID] = _fk("users")
    started_at: Mapped[datetime] = _ts()
    investigation_due_at: Mapped[datetime] = _ts(False)
    last_update_sent_at: Mapped[datetime | None] = _ts(False, True)
    lifted_by: Mapped[uuid.UUID | None] = _fk("users", True)
    lifted_at: Mapped[datetime | None] = _ts(False, True)
    lift_reason: Mapped[str | None] = mapped_column(Text)


class MgFlag(Base):
    __tablename__ = "mg_flags"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID | None] = _fk("mg_groups", True, "CASCADE")
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    reviewed_by: Mapped[uuid.UUID | None] = _fk("users", True)
    reviewed_at: Mapped[datetime | None] = _ts(False, True)
    created_at: Mapped[datetime] = _ts()


class MgTreasuryJournal(Base):
    __tablename__ = "mg_treasury_journal"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    entry_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event: Mapped[str] = mapped_column(String(30), nullable=False)
    bucket: Mapped[str] = mapped_column(String(16), nullable=False)
    side: Mapped[str] = mapped_column(String(9), nullable=False)
    delta_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    group_id: Mapped[uuid.UUID | None] = _fk("mg_groups", True)
    ref_type: Mapped[str | None] = mapped_column(String(24))
    ref_id: Mapped[str | None] = mapped_column(String(80))
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    actor_id: Mapped[uuid.UUID | None] = _fk("users", True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class MgSweep(Base):
    __tablename__ = "mg_sweeps"
    id: Mapped[uuid.UUID] = _uuid_pk()
    direction: Mapped[str] = mapped_column(String(10), nullable=False, default="to_bank")
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    transfer_date: Mapped[date] = mapped_column(Date, nullable=False)
    reference: Mapped[str] = mapped_column(String(120), nullable=False)
    proof_ref: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="in_transit")
    note: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[uuid.UUID] = _fk("users")
    confirmed_by: Mapped[uuid.UUID | None] = _fk("users", True)
    confirmed_at: Mapped[datetime | None] = _ts(False, True)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = _ts()


class MgBankRecon(Base):
    __tablename__ = "mg_bank_recons"
    id: Mapped[uuid.UUID] = _uuid_pk()
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    expected_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actual_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    difference_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[uuid.UUID] = _fk("users")
    created_at: Mapped[datetime] = _ts()


class MgFeeLedger(Base):
    __tablename__ = "mg_fee_ledger"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    group_id: Mapped[uuid.UUID | None] = _fk("mg_groups", True)
    user_id: Mapped[uuid.UUID | None] = _fk("users", True)
    source_type: Mapped[str | None] = mapped_column(String(24))
    source_id: Mapped[str | None] = mapped_column(String(80))
    settle_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reference: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class MgFeeSettlement(Base):
    __tablename__ = "mg_fee_settlements"
    id: Mapped[uuid.UUID] = _uuid_pk()
    period_label: Mapped[str] = mapped_column(String(40), nullable=False)
    amount_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reference: Mapped[str] = mapped_column(String(120), nullable=False)
    proof_ref: Mapped[str] = mapped_column(Text, nullable=False)
    transferred_by: Mapped[uuid.UUID] = _fk("users")
    approved_by: Mapped[uuid.UUID] = _fk("users")
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _ts()


class MgFeeSettlementItem(Base):
    __tablename__ = "mg_fee_settlement_items"
    fee_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("mg_fee_ledger.id"), primary_key=True)
    settlement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("mg_fee_settlements.id", ondelete="CASCADE"), nullable=False)


class MgSubscription(Base):
    __tablename__ = "mg_subscriptions"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    tier: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date | None] = mapped_column(Date)
    price_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    paid_by: Mapped[uuid.UUID | None] = _fk("users", True)
    payment_reference: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = _ts()


class MgSmsPref(Base):
    __tablename__ = "mg_sms_prefs"
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fee_shown_kobo: Mapped[int | None] = mapped_column(BigInteger)
    consented_at: Mapped[datetime | None] = _ts(False, True)
    updated_at: Mapped[datetime] = _ts()


class MgSmsCharge(Base):
    __tablename__ = "mg_sms_charges"
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = _fk("users")
    group_id: Mapped[uuid.UUID | None] = _fk("mg_groups", True)
    segments: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    fee_kobo: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reference: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    created_at: Mapped[datetime] = _ts()


class MgRotationSlot(Base):
    __tablename__ = "mg_rotation_slots"
    id: Mapped[uuid.UUID] = _uuid_pk()
    group_id: Mapped[uuid.UUID] = _fk("mg_groups", False, "CASCADE")
    member_id: Mapped[uuid.UUID] = _fk("mg_members")
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_for: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="scheduled")
    payout_withdrawal_id: Mapped[uuid.UUID | None] = _fk("mg_withdrawals", True)


class MgDayClosing(Base):
    __tablename__ = "mg_day_closings"
    id: Mapped[uuid.UUID] = _uuid_pk()
    closing_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_test: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    closed_by: Mapped[uuid.UUID | None] = _fk("users", True)
    created_at: Mapped[datetime] = _ts()


class MgAudit(Base):
    __tablename__ = "mg_audit"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    group_id: Mapped[uuid.UUID | None] = _fk("mg_groups", True)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = _fk("users", True)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = _ts()


class MgIdempotency(Base):
    __tablename__ = "mg_idempotency"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    endpoint: Mapped[str] = mapped_column(String(120), nullable=False)
    response: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()

import uuid
import enum
from datetime import datetime, timezone
from sqlalchemy import String, BigInteger, Boolean, ForeignKey, DateTime, Text, Enum
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import UUID
from app.core.database import Base


class TxType(str, enum.Enum):
    CREDIT = "credit"
    DEBIT  = "debit"


class TxCategory(str, enum.Enum):
    WALLET_FUNDING      = "wallet_funding"
    CONTRIBUTION        = "contribution"
    WITHDRAWAL          = "withdrawal"
    CHARGE              = "charge"
    OFFICER_CONTRIBUTION= "officer_contribution"
    REVERSAL            = "reversal"
    SMS_FEE             = "sms_fee"
    MANUAL_DEBIT        = "manual_debit"
    AIRTIME_CASH        = "airtime_cash"
    GROUP_CONTRIBUTION  = "group_contribution"   # MonieKing Groups: money paid into a group
    GROUP_PAYOUT        = "group_payout"         # MonieKing Groups: a refund or distribution credited to a wallet
    GROUP_SUBSCRIPTION  = "group_subscription"   # MonieKing Groups: the annual Premium subscription


class Wallet(Base):
    __tablename__ = "wallets"

    id:       Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)

    balance_kobo:         Mapped[int]      = mapped_column(BigInteger, default=0, nullable=False)
    virtual_account_number: Mapped[str | None] = mapped_column(String(20), unique=True)
    virtual_account_bank:   Mapped[str | None] = mapped_column(String(100))
    virtual_account_ref:    Mapped[str | None] = mapped_column(String(100), unique=True)
    virtual_account_name:   Mapped[str | None] = mapped_column(String(200))
    is_frozen: Mapped[bool] = mapped_column(Boolean, default=False)
    frozen_reason:    Mapped[str | None]      = mapped_column(Text, nullable=True)       # set when the SYSTEM froze it (see services/fund_guard.py)
    frozen_at:        Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    frozen_by_system: Mapped[bool]            = mapped_column(Boolean, default=False, server_default='false', nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    owner:        Mapped["User"]                  = relationship("User", back_populates="wallet")
    transactions: Mapped[list["WalletTransaction"]] = relationship("WalletTransaction", back_populates="wallet")


class WalletTransaction(Base):
    __tablename__ = "wallet_transactions"

    id:        Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    wallet_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("wallets.id", ondelete="CASCADE"), nullable=False)

    type:     Mapped[TxType]     = mapped_column(Enum(TxType, name="tx_type", values_callable=lambda x: [e.value for e in x]), nullable=False)
    category: Mapped[TxCategory] = mapped_column(Enum(TxCategory, name="tx_category", values_callable=lambda x: [e.value for e in x]), nullable=False)

    amount_kobo:       Mapped[int]      = mapped_column(BigInteger, nullable=False)
    balance_after_kobo:Mapped[int]      = mapped_column(BigInteger, nullable=False)
    reference:         Mapped[str]      = mapped_column(String(100), unique=True, nullable=False)
    description:       Mapped[str|None] = mapped_column(Text)

    related_card_id:       Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("contribution_cards.id", ondelete="SET NULL"))
    related_withdrawal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("withdrawals.id", ondelete="SET NULL"))
    initiated_by:          Mapped[uuid.UUID]        = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)

    # Generalized linkage for the universal receipt — covers every
    # transaction source, not just cards/withdrawals (migration 041).
    # Deliberately NOT a real FK: the source table varies by type, so
    # the receipt endpoint resolves it with a type-keyed lookup instead.
    related_entity_type: Mapped[str | None] = mapped_column(String(40))
    related_entity_id:   Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    wallet: Mapped["Wallet"] = relationship("Wallet", back_populates="transactions")

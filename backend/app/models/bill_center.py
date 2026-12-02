"""Bills Operations Center tables (migration 076)."""
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MonnifyWalletEvent(Base):
    """One debit or credit on the Monnify wallet that pays for bills, from a webhook or an imported statement."""
    __tablename__ = "monnify_wallet_events"

    id:         Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dedupe_key: Mapped[str]       = mapped_column(String(64), unique=True, nullable=False)
    source:     Mapped[str]       = mapped_column(String(12), nullable=False, default="webhook")
    event_type: Mapped[str]       = mapped_column(String(30), nullable=False)
    reference:  Mapped[str | None] = mapped_column(String(160), nullable=True)
    direction:  Mapped[str]       = mapped_column(String(7), nullable=False, default="unknown")
    amount_kobo: Mapped[int]      = mapped_column(BigInteger, nullable=False, default=0)
    balance_before_kobo: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    balance_after_kobo:  Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    narration:  Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    raw:        Mapped[dict]      = mapped_column(JSONB, nullable=False, default=dict)
    matched_request_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("bill_payment_requests.id", ondelete="SET NULL"), nullable=True)
    match_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)


class BillReconRun(Base):
    __tablename__ = "bill_recon_runs"

    id:           Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    period_start: Mapped[date]      = mapped_column(Date, nullable=False)
    period_end:   Mapped[date]      = mapped_column(Date, nullable=False)
    created_at:   Mapped[datetime]  = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    created_by:   Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    summary:      Mapped[dict]      = mapped_column(JSONB, nullable=False, default=dict)
    findings:     Mapped[list]      = mapped_column(JSONB, nullable=False, default=list)


class BillReconAck(Base):
    __tablename__ = "bill_recon_acks"

    finding_key: Mapped[str]      = mapped_column(String(160), primary_key=True)
    kind:        Mapped[str]      = mapped_column(String(40), nullable=False)
    note:        Mapped[str]      = mapped_column(String(300), nullable=False)
    acked_by:    Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    acked_at:    Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class SupplierIncident(Base):
    """A period in which a supplier's platform was unhealthy. Opened automatically by the breaker, closed by clean probes."""
    __tablename__ = "supplier_incidents"

    id:        Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    supplier:  Mapped[str]       = mapped_column(String(12), nullable=False)
    opened_at: Mapped[datetime]  = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trip_kind: Mapped[str]       = mapped_column(String(12), nullable=False, default="repeated")
    reason:    Mapped[str | None] = mapped_column(Text, nullable=True)
    clean_probes: Mapped[int]    = mapped_column(Integer, nullable=False, default=0)
    history_lossy: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    completeness_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    anchors_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    anchors_missing: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class SupplierBalanceLog(Base):
    __tablename__ = "supplier_balance_log"

    id:           Mapped[int]      = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    supplier:     Mapped[str]      = mapped_column(String(12), nullable=False)
    balance_kobo: Mapped[int]      = mapped_column(BigInteger, nullable=False)
    at:           Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)

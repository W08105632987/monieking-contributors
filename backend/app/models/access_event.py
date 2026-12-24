"""One row per interesting request, written by the server (see core/access_log.py and 082_access_events.sql)."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, SmallInteger, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AccessEvent(Base):
    __tablename__ = "access_events"

    id:          Mapped[int]               = mapped_column(BigInteger().with_variant(Integer(), "sqlite"), primary_key=True, autoincrement=True)
    at:          Mapped[datetime]          = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    user_id:     Mapped[uuid.UUID | None]  = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    visitor_key: Mapped[str]               = mapped_column(String(24), nullable=False)
    session_id:  Mapped[str | None]        = mapped_column(String(64), nullable=True)
    ip:          Mapped[str | None]        = mapped_column(String(64), nullable=True)
    user_agent:  Mapped[str | None]        = mapped_column(String(300), nullable=True)
    method:      Mapped[str]               = mapped_column(String(8), nullable=False)
    route:       Mapped[str]               = mapped_column(String(200), nullable=False)
    status:      Mapped[int]               = mapped_column(SmallInteger, nullable=False)
    duration_ms: Mapped[int | None]        = mapped_column(Integer, nullable=True)
    kind:        Mapped[str]               = mapped_column(String(12), nullable=False)
    detail:      Mapped[str | None]        = mapped_column(String(200), nullable=True)

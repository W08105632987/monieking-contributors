import uuid
import enum
from datetime import datetime, timezone
from sqlalchemy import String, Enum, Boolean, ForeignKey, DateTime, Text, Float, Integer, BigInteger, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.dialects.postgresql import UUID
from app.core.database import Base


class UserRole(str, enum.Enum):
    CUSTOMER       = "customer"
    OFFICER        = "officer"
    ADMIN          = "admin"
    DIRECTOR       = "director"
    SERVICE_WORKER = "service_worker"


class UserStatus(str, enum.Enum):
    ACTIVE               = "active"
    SUSPENDED            = "suspended"
    PENDING_VERIFICATION = "pending_verification"


class LocationConsentStatus(str, enum.Enum):
    NOT_ASKED = "not_asked"
    GRANTED   = "granted"
    DECLINED  = "declined"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # Short, human-friendly public identifier (e.g. 1000, 1001, ...) —
    # shown in the URL bar and UI instead of the UUID `id` above.
    # Assigned by the DB sequence `customer_number_seq`.
    customer_number: Mapped[int] = mapped_column(
        Integer, unique=True, index=True, nullable=False,
        server_default=text("nextval('customer_number_seq')"),
    )

    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role", values_callable=lambda x: [e.value for e in x]), nullable=False
    )
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone_number: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)

    # Bank details (customers + manual customers)
    bank_name:      Mapped[str | None] = mapped_column(String(100))
    bank_code:      Mapped[str | None] = mapped_column(String(10))
    account_number: Mapped[str | None] = mapped_column(String(20))
    account_name:   Mapped[str | None] = mapped_column(String(200))

    # Face verification image
    face_image_url: Mapped[str | None] = mapped_column(Text)

    # Next of kin
    next_of_kin_name:  Mapped[str | None] = mapped_column(String(200))
    next_of_kin_phone: Mapped[str | None] = mapped_column(String(20))

    # KYC (BVN/NIN) — CBN requires every Monnify reserved account to be
    # linked to at least one of these before it can be created at all.
    # We never store the raw number, only whether it's linked and the
    # last 4 digits for the user's own reference — see migration 014.
    bvn_linked:       Mapped[bool]          = mapped_column(Boolean, nullable=False, default=False)
    nin_linked:       Mapped[bool]          = mapped_column(Boolean, nullable=False, default=False)
    bvn_last4:        Mapped[str | None]    = mapped_column(String(4))
    nin_last4:        Mapped[str | None]    = mapped_column(String(4))
    kyc_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Zone assignment
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("zones.id", ondelete="SET NULL"), nullable=True
    )

    # Customer base geography — asked once, right after registration, via
    # a friendly consent screen with a Skip option. Used only to show
    # Directors which states their customer base is concentrated in;
    # never shown per-customer, only aggregated. detected_state is computed
    # server-side from lat/lng via nearest-centroid matching, not trusted
    # from the client.
    location_consent_status: Mapped[LocationConsentStatus] = mapped_column(
        Enum(LocationConsentStatus, name="location_consent_status", values_callable=lambda x: [e.value for e in x]),
        default=LocationConsentStatus.NOT_ASKED,
    )
    location_latitude:  Mapped[float | None] = mapped_column(Float, nullable=True)
    location_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    detected_state:      Mapped[str | None]  = mapped_column(String(50), nullable=True)

    # Temporary, single-use challenge storage for the WebAuthn ceremony —
    # cleared immediately after a successful verify, and rejected if
    # expired. Deliberately on the user row rather than Redis/a separate
    # table: challenges are short-lived (2 min) and per-user by nature,
    # so this is simpler than adding a new store for something this small.
    webauthn_challenge:            Mapped[str | None]      = mapped_column(String(255), nullable=True)
    webauthn_challenge_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Profile picture — Supabase Storage public URL, falls back to
    # initials-avatar in the UI when null
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Withdrawal-password brute-force protection (finding #7 — was
    # defined in config, never wired to anything)
    withdrawal_password_failed_attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    withdrawal_password_locked_until:    Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Escalating login lockout — same idea as the withdrawal-password
    # lockout above, applied to the login password. See
    # 010_login_lockout.sql for the escalation rules.
    login_failed_attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    login_locked_until:    Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    login_lockout_level:   Mapped[int] = mapped_column(default=0, server_default="0")

    # Forgot-password OTP (login password, sent via SMS)
    login_password_reset_otp_hash:       Mapped[str | None]      = mapped_column(String(255), nullable=True)
    login_password_reset_otp_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Who registered this user
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Marked by a director as a test account (removed by the cleanup tool before launch)
    is_test:    Mapped[bool]            = mapped_column(Boolean, default=False, server_default="false")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Manual customer (cash-paying, managed by officer)
    is_manual_customer:   Mapped[bool]            = mapped_column(Boolean, default=False)
    managing_officer_id:  Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # Officer-managed customers. `registered_name` is the name the officer used to register the person; once the NIN is verified
    # `full_name` becomes the NIN name (what the customer sees) and the officer keeps seeing `registered_name`.
    # `self_login_count` counts the customer's own sign-ins; at 5 the officer can no longer edit their details (migration 080).
    registered_name:        Mapped[str | None]      = mapped_column(Text, nullable=True)
    self_login_count:       Mapped[int]             = mapped_column(Integer, default=0, server_default="0", nullable=False)
    officer_edit_locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # An officer added to help this (self-registered) customer with the cooperative only (migration 081).
    coop_officer_id:        Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    coop_officer_linked_at: Mapped[datetime | None]  = mapped_column(DateTime(timezone=True), nullable=True)

    # True while the account uses a password MonieKing set (director reset, or registered by an officer/director):
    # the app keeps asking for a new password at every login until the person chooses their own. Migration 057.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)

    # Hashed passwords
    login_password_hash:      Mapped[str | None] = mapped_column(Text)
    withdrawal_password_hash: Mapped[str | None] = mapped_column(Text)
    payment_pin_hash:         Mapped[str | None] = mapped_column(Text)
    # Optional email (Module D2). `email` is only trusted for reset/alerts once email_verified_at is set.
    email:                    Mapped[str | None] = mapped_column(String(254))
    email_verified_at:        Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pending_email:            Mapped[str | None] = mapped_column(String(254))
    email_code_hash:          Mapped[str | None] = mapped_column(String(255))
    email_code_expires_at:    Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_code_attempts:      Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    phone_verified_at:        Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    phone_otp_hash:           Mapped[str | None] = mapped_column(String(255))
    phone_otp_expires_at:     Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    nin_encrypted:            Mapped[str | None] = mapped_column(Text, nullable=True)   # Fernet token, never the raw NIN
    phone_otp_attempts:       Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    password_reset_attempts:  Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    pin_failed_attempts:      Mapped[int]        = mapped_column(default=0, server_default="0")
    pin_locked_until:         Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Set when an officer taps "mark as contacted" on this customer from
    # the inactive-customers list (see customer_stats_service.py). NULL =
    # never contacted. Not role-restricted at the DB level — see 020_
    # migration comment.
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Admin CRM 2FA — see 022_admin_two_factor.sql for why these are
    # separate from the password-reset OTP pair above.
    two_factor_otp_hash:       Mapped[str | None] = mapped_column(Text, nullable=True)
    two_factor_otp_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Legal acceptance — see 028_legal_acceptance.sql
    terms_accepted_at:      Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    terms_accepted_version: Mapped[str | None] = mapped_column(String(20), nullable=True)

    # SMS transaction notifications preference — see 032_sms_subscription_and_wallet_overdraft.sql
    sms_alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # SMS charges piling up for a customer who has no wallet (managed by an officer);
    # taken off the card at withdrawal together with the normal charge.
    sms_accrued_kobo: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0", nullable=False)

    # Service Worker profile — see 036_service_worker_and_job_pool.sql
    onboarding_completed:  Mapped[bool]         = mapped_column(Boolean, default=False, server_default="false")
    state_of_residence:    Mapped[str | None]   = mapped_column(String(50), nullable=True)
    referral_code:         Mapped[str | None]   = mapped_column(String(20), unique=True, nullable=True)
    commission_balance_kobo: Mapped[int]        = mapped_column(default=0, server_default="0")
    commission_held_kobo:    Mapped[int]         = mapped_column(default=0, server_default="0")  # held pending dispute
    commission_debt_kobo:    Mapped[int]         = mapped_column(default=0, server_default="0")  # owed from reversed commission

    # Service workers: 'affiliated' (commission earner, has a wallet and payouts) or 'company' (works on the company
    # account: no commission, no wallet, no payout). NULL is read as 'affiliated'. See 071_worker_types.sql
    worker_type:                Mapped[str | None]      = mapped_column(String(10), nullable=True)

    # Officers: 'salary' or 'affiliated' (commission). NULL = not classified yet. See 066_affiliated_officers.sql
    officer_type:               Mapped[str | None]      = mapped_column(String(12), nullable=True)
    officer_commission_percent: Mapped[int | None]      = mapped_column(nullable=True)          # NULL = the global setting
    officer_welcome_seen_at:    Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Customers: set only when the server receives the 'Join WhatsApp group' tap. NULL = the pop-up keeps coming back.
    whatsapp_joined_at:         Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # On a CUSTOMER: the one officer who earns commission on this customer's withdrawals. The director controls it.
    commission_officer_id:      Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


    @property
    def has_withdrawal_password(self) -> bool:
        """Lets the frontend tell first-time setup (no current password to
        verify) apart from an actual change — without exposing the hash."""
        return self.withdrawal_password_hash is not None or bool(getattr(self, "_cached_has_withdrawal_password", False))

    @property
    def phone_verified(self) -> bool:
        return self.phone_verified_at is not None

    @property
    def kyc_complete(self) -> bool:
        return bool(self.nin_linked or self.bvn_linked)

    @property
    def email_verified(self) -> bool:
        return bool(self.email and self.email_verified_at)

    @property
    def has_payment_pin(self) -> bool:
        return self.payment_pin_hash is not None or bool(getattr(self, "_cached_has_payment_pin", False))

    status: Mapped[UserStatus] = mapped_column(
        Enum(UserStatus, name="user_status", values_callable=lambda x: [e.value for e in x]), default=UserStatus.PENDING_VERIFICATION
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # Relationships
    wallet: Mapped["Wallet"] = relationship("Wallet", back_populates="owner", uselist=False)
    cards:  Mapped[list["ContributionCard"]] = relationship("ContributionCard", back_populates="owner")
    zone:   Mapped["Zone | None"] = relationship("Zone", foreign_keys=[zone_id])

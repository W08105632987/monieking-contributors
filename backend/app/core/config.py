from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache
from typing import List


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ───────────────────────────────────────────────────────
    APP_ENV: str = "development"
    APP_NAME: str = "MonieKing Contributors"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = False
    # Trust the proxy's X-Forwarded-For (right-most entry only). Always on when APP_ENV=production.
    TRUST_PROXY_HEADERS: bool = False

    # ── Database ──────────────────────────────────────────────────
    DATABASE_URL: str = ""
    DATABASE_URL_SYNC: str = ""
    # Connection pool PER WORKER. Total = workers x (size + overflow); keep it under your database pooler limit.
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 5
    # Celery workers/beat run short jobs, each in its own event loop. They should NOT hold idle connections (they would eat the
    # pooler's connection limit and a pooled connection cannot safely be reused across event loops). celery_app.py turns this on.
    DB_USE_NULL_POOL: bool = False
    # Refuse request bodies larger than this (bytes). Uploads are base64 JSON, so 12 MB covers an 8 MB file.
    # Store uploaded ID documents in a PRIVATE bucket and hand out short-lived links (see utils/private_files.py).
    PRIVATE_DOCUMENTS: bool = False
    MAX_REQUEST_BODY_BYTES: int = 12 * 1024 * 1024

    # ── Supabase ──────────────────────────────────────────────────
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""

    # ── CORS ──────────────────────────────────────────────────────
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173,http://localhost:3001"

    # ── Web Push / VAPID ──────────────────────────────────────────
    # Free, open standard — no Firebase/APNs account needed. Generate a
    # real pair for production with: python backend/scripts/generate_vapid_keys.py
    # (see that script's own docstring). The PEM below is throwaway test
    # data for local dev only; never ship it to production.
    VAPID_PRIVATE_KEY_PEM: str = ""
    VAPID_PUBLIC_KEY_B64: str = ""
    VAPID_SUBJECT: str = "mailto:support@monieking.com"

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",")]

    @property
    def webauthn_origin_list(self) -> List[str]:
        # Comma-separated, same pattern as CORS_ORIGINS — lets biometric
        # login/enrollment work correctly from BOTH localhost and a
        # Cloudflare Tunnel domain (or any other origin you're testing
        # from) at the same time, without needing to restart the backend
        # with different settings to switch between them.
        return [o.strip() for o in self.WEBAUTHN_ORIGIN.split(",")]

    # ── Monnify ───────────────────────────────────────────────────
    MONNIFY_BASE_URL: str = "https://sandbox.monnify.com"
    MONNIFY_API_KEY: str = ""
    MONNIFY_SECRET_KEY: str = ""
    MONNIFY_CONTRACT_CODE: str = ""
    MONNIFY_WEBHOOK_SECRET: str = ""
    # Re-ask Monnify to confirm every payment before crediting (defence in depth). Turn on once tested on live.
    MONNIFY_WEBHOOK_REQUERY: bool = False
    MONNIFY_SOURCE_ACCOUNT_NUMBER: str = "5856364342"  

    YOUVERIFY_BASE_URL: str = "https://api.youverify.co"
    YOUVERIFY_TOKEN: str = ""

    # ── Techhub NIN/BVN verification (migration 046) ──────────────
    # Backend env only. Never logged, never sent to the browser.
    TECHHUB_API_KEY: str = ""
    TECHHUB_BASE_URL: str = "https://techhubltd.co/api/verification"
    # Fernet key(s) used to encrypt stored lookup results. Comma-separated
    # so a new key can be added in front for rotation (oldest still decrypts).
    # Generate: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    VERIFICATION_ENCRYPTION_KEY: str = ""
    # Optional dedicated Fernet key for the customer NIN vault; falls back to VERIFICATION_ENCRYPTION_KEY.
    NIN_ENCRYPTION_KEY: str = ""

    # ── Redis ─────────────────────────────────────────────────────
    REDIS_URL: str = "redis://localhost:6379/0"

    # ── WebAuthn ──────────────────────────────────────────────────
    WEBAUTHN_RP_ID: str = "localhost"
    WEBAUTHN_RP_NAME: str = "MonieKing Contributors"
    WEBAUTHN_ORIGIN: str = "http://localhost:3000"

    # ── Sentry ───────────────────────────────────────────────────
    SENTRY_DSN: str = ""

    # ── SMS ───────────────────────────────────────────────────────
    TERMII_API_KEY: str = ""
    TERMII_SENDER_ID: str = "MonieKing"

    # ── Email (SMTP) — for system-health alerts, see integrations/email_sender.py.
    # Plain SMTP rather than a vendor SDK deliberately: works with
    # Gmail, SendGrid, Mailgun, SES, or any provider's SMTP relay
    # without a new dependency per-provider, matching how Termii is the
    # only SMS integration rather than juggling several. ─────────────
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "alerts@monieking.app"
    SMTP_USE_TLS: bool = True
    SMTP_REPLY_TO: str = ""                 # where replies to system emails should go (a monitored mailbox)
    # Optional HTTPS email API (Resend). Preferred over SMTP when set: it works from hosts that block SMTP ports,
    # and a domain verified there gets SPF/DKIM set up for you. SMTP stays as the automatic fallback.
    RESEND_API_KEY: str = ""

    # ── System health monitoring — where alerts go. Deliberately NOT
    # tied to a user account (no email field exists on User at all
    # today) — these are the operator's own contact details, set once
    # in .env, completely separate from any customer/staff data. ─────
    ALERT_EMAIL_TO: str = ""             # comma-separated if more than one
    ALERT_PHONE_TO: str = ""             # comma-separated if more than one
    ALERT_HEARTBEAT_URL: str = ""        # an EXTERNAL watchdog (Healthchecks.io / Better Stack) pinged every monitor run:
                                         # if our servers die, the pings stop and THEY email you. The only way to hear "Railway is down".
    # GYKDATASUB (https://gykdatasub.com): VTU supplier for cheap data, backup airtime, and Airtime-to-Cash.
    GYK_API_KEY: str = ""                                  # Developer Hub > API Authorization Token. NEVER paste it into chats or screenshots.
    # The API does NOT live on gykdatasub.com (that is only their website). Their own app talks to this host, which carries their white-label platform.
    GYK_BASE_URL: str = "https://gykdatasub15072026.kalidevelopers.com.ng"
    # Every endpoint path is a setting because the documentation, their app and the live server disagree. scripts/diagnose_gyk.py probes the candidates
    # and prints the exact values to use. /api/v1/user/ and /api/v1/dataplan/ are CONFIRMED to work with an API key; the others are best guesses until probed.
    GYK_USER_PATH: str = "/api/v1/user/"
    GYK_PLANS_PATH: str = "/api/v1/dataplan/"
    GYK_HISTORY_PATH: str = "/api/v1/wallet_history/"
    GYK_A2C_PATH: str = "/api/v1/a2c/"
    GYK_FEES_PATH: str = "/api/details/fees/"                  # public; confirmed working
    GYK_AIRTIME_PATH: str = "/api/topup/"
    GYK_DATA_PATH: str = "/api/v1/data/"
    GYK_PRICE_FIELD: str = ""                              # the plan-row field holding the price for OUR account level, if rows carry several (see diagnose output)
    GYK_TRANSACTION_PIN: str = ""                          # only if purchases through the API also require your account PIN
    GYK_MIN_WALLET_NAIRA: int = 10000                      # warn when the GYKDATASUB wallet falls below this
    GYK_UNMATCHED_FAIL_MINUTES: int = 90                   # DEPRECATED, no longer used: an unmatched purchase is now flagged for review, and refunded only at BILLS_AUTO_REFUND_AFTER_HOURS
    BILLS_REVIEW_AFTER_MINUTES: int = 120                   # GYKDATASUB: it cannot look a purchase up, so a person looks sooner than never
    BILLS_REVIEW_AFTER_MINUTES_MONNIFY: int = 30            # Monnify says anything IN_PROGRESS past 15-30 minutes should be sent to them with its reference
    BILLS_AUTO_REFUND_AFTER_HOURS: int = 24
    BILLS_INCIDENT_HOLD_HOURS: int = 72                      # a payment caught in a supplier incident is held at most this long before it is refunded
    SUPPLIER_INFRA_TRIP_AFTER: int = 2                       # infrastructure faults (unreadable reply, 5xx, timeout) inside the window that pause a supplier
    SUPPLIER_INFRA_WINDOW_SECONDS: int = 600
    SUPPLIER_CLEAN_PROBES_TO_REOPEN: int = 2                 # consecutive clean read-only probes before a paused supplier sells again
    SUPPLIER_MIN_ANCHORS: int = 2                            # known-delivered purchases that must reappear in a repaired history before its silence counts as proof                # a payment the supplier still cannot confirm after this long is refunded to the customer's wallet (0 = never auto-refund)
    BILLS_NEVER_SENT_AFTER_SECONDS: int = 180              # a pending payment whose supplier call was never started (server restarted mid-payment) is refunded after this long
    MONNIFY_MIN_WALLET_NAIRA: int = 20000    # warn when the Monnify wallet that pays for bills falls below this
    TERMII_MIN_BALANCE_NAIRA: int = 1000     # warn when SMS credit falls below this
    TERMII_CHANNEL: str = "generic"          # "dnd" delivers to Do-Not-Disturb numbers (needs an approved sender ID)
    ERROR_RATE_WARN_PER_5MIN: int = 20       # ERROR log lines in 5 minutes
    ERROR_RATE_DOWN_PER_5MIN: int = 100
    MANUAL_MONEY_ALERT_NAIRA: int = 50000    # every manual credit at or above this (and every manual debit) emails the operators
    HEALTH_CHECK_ALERT_COOLDOWN_MINUTES: int = 20   # don't re-SMS every 2 minutes for the same ongoing outage
    HEALTH_CHECK_DB_LATENCY_WARN_MS: int = 500
    HEALTH_CHECK_DB_LATENCY_CRITICAL_MS: int = 2000

    # ── Log retention (keeps the free database small; only health_check_results and analytics_events are touched) ──
    LOG_RETENTION_ENABLED: bool = True      # false = the nightly prune does nothing
    LOG_RETENTION_DRY_RUN: bool = False     # true = only count and log what WOULD be removed
    HEALTH_RETENTION_DAYS: int = 7          # never less than 3, whatever is set here
    ANALYTICS_RETENTION_DAYS: int = 60      # never less than 14, whatever is set here
    SUPPLIER_BALANCE_LOG_RETENTION_DAYS: int = 30   # never less than 7, whatever is set here

    # ── Financial constants ───────────────────────────────────────
    CARD_TOTAL_MONTHS: int = 12
    CARD_DAYS_PER_MONTH: int = 31
    CARD_TOTAL_DAYS: int = 372          # 12 × 31
    WITHDRAWAL_SLA_HOURS: int = 24
    MAX_FOOD_CARDS_PER_CUSTOMER: int = 2
    MIN_REGULAR_CARD_RATE_KOBO: int = 5000    # ₦50 — the real floor; directors can raise it in Business Settings
    MAX_LOGIN_ATTEMPTS: int = 5
    LOCKOUT_MINUTES: int = 15    # withdrawal-password lockout duration — see withdrawal_auth_service.py
    LOGIN_LOCKOUT_INITIAL_HOURS: float = 1.0
    LOGIN_LOCKOUT_ESCALATED_HOURS: float = 3.0

    # ── Session cookies ───────────────────────────────────────────
    # COOKIE_SECURE must be True in production (cookies only sent over
    # HTTPS) — kept False by default only so local http://localhost dev
    # still works; APP_ENV=production forces it True regardless (see
    # cookie_secure property below) so a forgotten .env flag can't
    # accidentally ship an insecure cookie.
    COOKIE_SECURE: bool = False
    COOKIE_DOMAIN: str = ""   # e.g. ".monieking.app" in production; blank = host-only in dev
    ACCESS_TOKEN_COOKIE_MAX_AGE: int = 3600        # 1 hour, matches Supabase's default access token lifetime
    REFRESH_TOKEN_COOKIE_MAX_AGE: int = 60 * 60 * 24 * 30  # 30 days

    @property
    def cookie_secure(self) -> bool:
        return True if self.APP_ENV == "production" else self.COOKIE_SECURE


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

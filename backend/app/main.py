"""
MonieKing Contributors — FastAPI Application
"""
from fastapi import FastAPI, Request, status, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
import logging
import traceback
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.core.public_errors import GENERIC_MESSAGE, UNAVAILABLE_MESSAGE, public_message

from app.core.config import settings
from app.core.database import engine
from app.core.timing import TimingMiddleware, instrument_engine
from app.core.limiter import limiter

logger = logging.getLogger(__name__)

# ── Sentry — was installed (sentry-sdk in requirements.txt) but never
# actually initialized anywhere. Gated on SENTRY_DSN being set so a
# blank/dev environment doesn't try to connect anywhere; this is the
# "catch every unhandled exception automatically" layer that
# complements the purpose-built health-monitor checks (health_service.py)
# — Sentry tells you an endpoint is throwing, the health monitor tells
# you the database is slow or a payment provider is unreachable, which
# Sentry alone wouldn't notice.
def _scrub_sentry_event(event, hint):
    """Never let a SIM transfer PIN, an OTP or a PIN reach an error-reporting service. The whole Airtime to Cash request body is
    dropped, and any field with a PIN/OTP-like name is masked everywhere else."""
    req = event.get("request") or {}
    if "/airtime-cash/" in str(req.get("url", "")):
        req.pop("data", None)
    data = req.get("data")
    if isinstance(data, dict):
        for key in list(data):
            if key.lower() in ("simpin", "sim_pin", "pin", "otp", "password", "withdrawal_password"):
                data[key] = "[Filtered]"
    return event


if settings.SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.APP_ENV,
        integrations=[FastApiIntegration()],
        before_send=_scrub_sentry_event,
        traces_sample_rate=0.1,   # 10% of requests get full performance tracing — enough to spot trends without the overhead/cost of tracing every request
    )

app = FastAPI(
    title="MonieKing Contributors",
    version="0.1.0",
    # Interactive API docs are free reconnaissance for an attacker if left
    # public in production — only served when DEBUG is explicitly on.
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    openapi_url="/openapi.json" if settings.DEBUG else None,   # the full endpoint map is reconnaissance too
)

# ── Rate limiting — was installed, never wired up. Applied per-route
# below (auth, withdrawal-password checks) rather than globally, since a
# single global limit would also throttle high-frequency legitimate
# polling (notifications, instant-message ticker, etc). ──
app.state.limiter = limiter

from fastapi.responses import JSONResponse as _CoopJSON  # noqa: E402
from app.coop.errors import CoopError as _CoopError  # noqa: E402
from app.coop.defs import SettingError as _CoopSettingError  # noqa: E402


from app.groups.errors import GroupError as _GroupError  # noqa: E402
from app.groups.defs import SettingError as _GroupSettingError  # noqa: E402


@app.exception_handler(_GroupError)
async def _group_error_handler(request, exc: _GroupError):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=exc.status, content={"detail": exc.message, "code": exc.code, **({"data": exc.data} if exc.data else {})})


@app.exception_handler(_GroupSettingError)
async def _group_setting_error_handler(request, exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=400, content={"detail": str(exc), "code": "bad_setting"})


@app.exception_handler(_CoopError)
async def _coop_error_handler(request, exc: _CoopError):
    return _CoopJSON(status_code=exc.status, content={"detail": exc.message, "code": exc.code, **exc.data})


@app.exception_handler(_CoopSettingError)
async def _coop_setting_error_handler(request, exc):
    return _CoopJSON(status_code=400, content={"detail": str(exc), "code": "setting_error"})

# ── Timing instrumentation — remove once debugging is done ────────
instrument_engine(engine)
app.add_middleware(TimingMiddleware)

# ── CORS — explicit allowlist only. The wildcard "*" combined with
# allow_credentials=True is functionally "trust any website with
# credentials" — browsers only allow that combination because Starlette
# reflects the actual Origin header back, defeating the purpose of an
# allowlist entirely. Add real deployed frontend origins here as they're
# known, never re-add "*". ──
from app.core.origin_guard import OriginGuardMiddleware
app.add_middleware(OriginGuardMiddleware)   # inside CORS, so its 403 still carries CORS headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept", "Accept-Language", "Idempotency-Key", "X-MonieKing-Client", "X-Requested-With",
                   # An officer acting for a customer in the cooperative. Without these two the browser blocks the request before it is sent
                   # ("network error"), which made the app think the server was down.
                   "X-Acting-As", "X-Customer-Present",
                   # the app's analytics session id, so the server-side access log and the browser tracker describe the same visitor
                   "X-MonieKing-Session"],
    expose_headers=["Content-Disposition", "Retry-After"],
    max_age=600,
)


# ── Bank-grade HTTP security headers ──────────────────────────────
# Every response gets these headers. They don't cost a single DB query
# but shut down entire categories of attack (XSS, clickjacking, MIME
# sniffing, referrer leaking, camera/mic/geolocation abuse).
# Starlette doesn't have a built-in security-headers middleware, so
# we add our own thin wrapper.
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response: StarletteResponse = await call_next(request)

        # ── Content-Security-Policy ──
        # Restricts which origins can serve scripts, styles, images, fonts,
        # and connections. 'self' = same origin only. data: for inline SVGs
        # and base64 images. 'unsafe-inline' for styles only (many UI
        # libraries inject <style> tags). Scripts are NOT allowed inline —
        # this blocks reflected XSS payloads.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: blob: https:; "
            "connect-src 'self' https://api.monnify.com https://sandbox.monnify.com; "
            "frame-ancestors 'none'; "
            "base-uri 'self'; "
            "form-action 'self';"
        )

        # ── Strict-Transport-Security ──
        # Force HTTPS for 1 year, include subdomains, allow HSTS preload.
        # Once a browser sees this header it will NEVER make a plain HTTP
        # request to this domain — even if the user types http://…
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains; preload"
        )

        # ── X-Content-Type-Options ──
        # Prevents browsers from sniffing a response away from the declared
        # Content-Type. Stops attacks that upload a .jpg containing JS and
        # trick the browser into executing it.
        response.headers["X-Content-Type-Options"] = "nosniff"

        # ── X-Frame-Options ──
        # Prevents the page from being embedded in an <iframe> on another
        # site (clickjacking). DENY is strictest — not even same-origin
        # framing is allowed, which is correct for a financial app.
        response.headers["X-Frame-Options"] = "DENY"

        # ── Referrer-Policy ──
        # Controls what the Referer header leaks when navigating away.
        # strict-origin-when-cross-origin sends only the origin (no path)
        # on cross-origin requests, and full URL on same-origin.
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-site"
        response.headers["X-Permitted-Cross-Domain-Policies"] = "none"
        if "server" in response.headers:
            del response.headers["server"]

        # ── Permissions-Policy ──
        # Disables browser features the app never uses (camera, mic,
        # geolocation, payment, USB). Even if a XSS payload runs, it
        # can't silently activate the camera or read the GPS.
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), "
            "payment=(), usb=(), magnetometer=(), gyroscope=()"
        )

        # ── Cache-Control for API responses ──
        # Financial data must never be cached by proxies or shared caches.
        # no-store tells the browser not to write the response to disk at
        # all, no-cache forces revalidation every time, private blocks
        # CDN/proxy caching.
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, no-cache, private, must-revalidate"
            response.headers["Pragma"] = "no-cache"

        return response

app.add_middleware(SecurityHeadersMiddleware)

# Count ERROR log lines per minute so the monitor can alert on an error storm.
from app.core.log_counter import install_error_counter
install_error_counter()

# Director journal: records every state-changing action by a director/admin (see core/journal.py).
from app.core.journal import JournalMiddleware
app.add_middleware(JournalMiddleware)

# Server-side access log: every login attempt, every state-changing request, every first visit, and signed-in presence (see core/access_log.py).
from app.core.access_log import AccessLogMiddleware
app.add_middleware(AccessLogMiddleware)

# ── Real client IP behind the proxy + request size cap. Added LAST so they run FIRST (outermost). ──
from app.core.client_ip import TrustedProxyMiddleware
from app.core.body_limit import BodySizeLimitMiddleware
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(TrustedProxyMiddleware)


# ── Import and mount routers AFTER middleware ──────────────────────
from app.api.v1.routes import (
    auth, users, wallets, cards, notifications, admin, withdrawals,
    settings as settings_routes, instant_messages, promo_banners, zones,
    webauthn as webauthn_routes, disputes, identity_services, bill_payments, seasonal, cleanup, zonal_customers, customer_admin, officer_earnings, system_alerts, airtime_cash, email_account, kyc,
    customer_stats, auth_admin, admin_crm, analytics, system_health,
    food_collections,
    food_ledger,
    push,
)
from app.api.v1.routes.webhooks import router as webhook_router
from app.api.v1.routes.maintenance import router as maintenance_router
from app.api.v1.routes.sms_admin import router as sms_admin_router
from app.api.v1.routes.director_customers import router as director_customers_router
from app.api.v1.routes.director_funding_fees import router as director_funding_fees_router
from app.api.v1.routes.director_accounting import router as director_accounting_router
from app.api.v1.routes.director_funds import router as director_funds_router
from app.api.v1.routes.director_monnify import router as director_monnify_router
from app.api.v1.routes.bills_center import router as bills_center_router
from app.api.v1.routes.director_journal import router as director_journal_router
from app.api.v1.routes.community import router as community_router
from app.api.v1.routes.zone_customers import router as zone_customers_router
from app.api.v1.routes.food_conversion import router as food_conversion_router
from app.api.v1.routes.worker import router as worker_router
from app.api.v1.routes.manual_services import router as manual_services_router
from app.api.v1.routes.service_templates import router as service_templates_router
from app.api.v1.routes.coop import router as coop_router
from app.api.v1.routes.groups import router as groups_router
from app.api.v1.routes.groups_staff import router as groups_staff_router
from app.api.v1.routes.director_todo import router as director_todo_router
from app.api.v1.routes.coop_admin import router as coop_admin_router
from app.api.v1.routes.coop_admin_more import router as coop_admin_more_router
from app.api.v1.routes.coop_more import router as coop_more_router
from app.api.v1.routes.coop_officer import router as coop_officer_router
from app.verification.routes import router as verification_router
from app.history.routes import router as history_router
from app.provider.routes import router as provider_router

PREFIX = "/api/v1"

app.include_router(auth.router,          prefix=PREFIX)
app.include_router(auth_admin.router,    prefix=PREFIX)
app.include_router(users.router,         prefix=PREFIX)
app.include_router(wallets.router,       prefix=PREFIX)
app.include_router(cards.router,         prefix=PREFIX)
app.include_router(settings_routes.router,  prefix=PREFIX)
app.include_router(instant_messages.router, prefix=PREFIX)
app.include_router(promo_banners.router,    prefix=PREFIX)
app.include_router(zones.router,            prefix=PREFIX)
app.include_router(withdrawals.router,   prefix=PREFIX)
app.include_router(notifications.router, prefix=PREFIX)
app.include_router(admin.router,         prefix=PREFIX)
app.include_router(webauthn_routes.router, prefix=PREFIX)
from app.api.v1.routes.marking_disputes import router as marking_disputes_router
app.include_router(marking_disputes_router, prefix=PREFIX)  # before disputes: /disputes/marking must win over /disputes/{id}
app.include_router(disputes.router,       prefix=PREFIX)
app.include_router(identity_services.router, prefix=PREFIX)
app.include_router(bill_payments.router,     prefix=PREFIX)
app.include_router(seasonal.router,          prefix=PREFIX)
app.include_router(cleanup.router,           prefix=PREFIX)
app.include_router(customer_admin.router,     prefix=PREFIX)
app.include_router(officer_earnings.router,   prefix=PREFIX)
app.include_router(system_alerts.router,      prefix=PREFIX)
app.include_router(airtime_cash.router,       prefix=PREFIX)
app.include_router(email_account.router,      prefix=PREFIX)
app.include_router(kyc.router,                prefix=PREFIX)
app.include_router(zonal_customers.router,   prefix=PREFIX)
app.include_router(customer_stats.router,    prefix=PREFIX)
app.include_router(admin_crm.router,         prefix=PREFIX)
app.include_router(analytics.router,         prefix=PREFIX)
app.include_router(system_health.router,     prefix=PREFIX)
app.include_router(food_collections.router,  prefix=PREFIX)
app.include_router(food_ledger.router,       prefix=PREFIX)
app.include_router(push.router,              prefix=PREFIX)
app.include_router(worker_router,            prefix=PREFIX)
app.include_router(manual_services_router,   prefix=PREFIX)
app.include_router(service_templates_router, prefix=PREFIX)
app.include_router(verification_router, prefix=PREFIX)
app.include_router(history_router, prefix=PREFIX)
app.include_router(provider_router, prefix=PREFIX)
app.include_router(coop_admin_router, prefix=PREFIX)  # before coop_router: fixed /coop/admin paths first
app.include_router(coop_officer_router, prefix=PREFIX)  # fixed /coop/officer paths, before coop_router
app.include_router(groups_staff_router, prefix=PREFIX)  # MonieKing Groups: staff side first, fixed /groups-admin paths
app.include_router(director_todo_router, prefix=PREFIX)  # director to-do list and duty badges
app.include_router(groups_router, prefix=PREFIX)
app.include_router(coop_admin_more_router, prefix=PREFIX)
app.include_router(coop_router, prefix=PREFIX)
app.include_router(coop_more_router, prefix=PREFIX)
app.include_router(maintenance_router, prefix=PREFIX)
app.include_router(sms_admin_router, prefix=PREFIX)
app.include_router(director_customers_router, prefix=PREFIX)
app.include_router(director_funding_fees_router, prefix=PREFIX)
app.include_router(director_accounting_router, prefix=PREFIX)
app.include_router(director_funds_router, prefix=PREFIX)
app.include_router(director_monnify_router, prefix=PREFIX)
app.include_router(bills_center_router, prefix=PREFIX)
app.include_router(director_journal_router, prefix=PREFIX)
app.include_router(community_router, prefix=PREFIX)
app.include_router(zone_customers_router, prefix=PREFIX)
app.include_router(food_conversion_router, prefix=PREFIX)
app.include_router(webhook_router)
app.include_router(webhook_router,           prefix=PREFIX)


# ── Global error handler — full detail logged server-side, only a
# generic message ever goes back to the client. Returning str(exc)
# directly used to leak query fragments, file paths, and library
# internals to anyone probing the API. ──
def _cors_headers(request: Request) -> dict[str, str]:
    # Starlette runs these handlers in ServerErrorMiddleware / ExceptionMiddleware, which sit OUTSIDE (or can
    # bypass) CORSMiddleware — so without this, error responses reach the browser with no
    # Access-Control-Allow-Origin header and show up as a misleading CORS error.
    headers: dict[str, str] = {}
    origin = request.headers.get("origin")
    if origin and origin in settings.cors_origins_list:
        headers["Access-Control-Allow-Origin"] = origin
        headers["Access-Control-Allow-Credentials"] = "true"
        headers["Vary"] = "Origin"
    return headers


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    traceback.print_exc()
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": GENERIC_MESSAGE},
        headers=_cors_headers(request),
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Same body shape as FastAPI's default. Only server-side failures (5xx) are sanitised: deliberate 4xx business
    messages ("Insufficient balance") pass through untouched, but a 502/503 carrying provider text never reaches a
    customer."""
    detail = exc.detail
    if exc.status_code >= 500:
        logger.warning("[http %s] %s %s: %s", exc.status_code, request.method, request.url.path, detail)
        if isinstance(detail, str):
            detail = public_message(
                detail, UNAVAILABLE_MESSAGE if exc.status_code in (502, 503, 504) else GENERIC_MESSAGE,
            )
    headers = dict(getattr(exc, "headers", None) or {})
    headers.update(_cors_headers(request))
    return JSONResponse(status_code=exc.status_code, content={"detail": detail}, headers=headers)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
    response = JSONResponse(
        status_code=429,
        content={"detail": "You're doing that too quickly. Please wait a moment and try again."},
        headers=_cors_headers(request),
    )
    try:
        # slowapi adds Retry-After / X-RateLimit-* headers when it can.
        response = request.app.state.limiter._inject_headers(response, request.state.view_rate_limit)
    except Exception:
        pass
    return response

# ── Health & root ─────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok", "app": "MonieKing Contributors"}

@app.get("/health/ready")
async def health_ready():
    """DEEP health: answers 200 only if the database AND Redis really respond. Point uptime monitors and Railway's health check at
    THIS (not /health, which would still say "ok" while the database is down). 503 = take me out of rotation / alert someone."""
    import asyncio as _a
    from fastapi.responses import JSONResponse
    from sqlalchemy import text as _t
    problems = {}
    try:
        async with engine.connect() as conn:
            await _a.wait_for(conn.execute(_t("SELECT 1")), timeout=4)
    except Exception as e:  # noqa: BLE001
        problems["database"] = "unavailable"
    try:
        from app.core.redis_client import get_redis
        await _a.wait_for(get_redis().ping(), timeout=2)
    except Exception as e:  # noqa: BLE001
        problems["redis"] = "unavailable"
    if problems:
        # Public endpoint: say only THAT it is unhealthy. The details go to the logs, not to whoever is asking.
        import logging as _l
        _l.getLogger("monieking.health").error("readiness check failed: %s", problems)
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok"}


@app.get(f"{PREFIX}/health")
async def health_versioned():
    # Same as /health above, but under /api/v1 — the frontend's Vite dev
    # proxy (and presumably the production reverse proxy too) only
    # forwards /api/*, not the bare /health path, so the maintenance-page
    # "is the server back yet?" check needs this one specifically.
    return {"status": "ok", "app": "MonieKing Contributors"}

from app.core.dependencies import DirectorOrAdmin as _DirectorOrAdmin


@app.get(f"{PREFIX}/health/auth-config")
async def health_auth_config(_staff: _DirectorOrAdmin):
    # SECURITY (finding S-12): this was open to the whole internet and printed pieces of the Supabase service-role
    # key and of the JWT signing secret. Now it needs a director/admin login and never shows any part of a secret.
    import httpx
    clean_url = settings.SUPABASE_URL.strip().strip('"').strip("'").rstrip("/")
    clean_key = settings.SUPABASE_SERVICE_ROLE_KEY.strip().strip('"').strip("'")
    status_code = None
    body_snippet = None
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                f"{clean_url}/auth/v1/settings",
                headers={"apikey": clean_key, "Authorization": f"Bearer {clean_key}"}
            )
            status_code = resp.status_code
            body_snippet = resp.text[:150]
    except Exception as e:
        body_snippet = f"Error: {e}"

    return {
        "app_env": settings.APP_ENV,
        "cookie_domain": settings.COOKIE_DOMAIN,
        "cookie_secure": settings.cookie_secure,
        "cors_origins": settings.cors_origins_list,
        "supabase_url": clean_url,
        "service_role_key_set": bool(clean_key),
        "jwt_secret_set": bool(settings.SUPABASE_JWT_SECRET),
        "supabase_connectivity_status": status_code,
        "supabase_connectivity_response": body_snippet,
    }


@app.get("/")
async def root():
    return {"message": "MonieKing Contributors API is running."}

# ── Debug: list all routes — was public with zero auth, free API
# reconnaissance for anyone. Now Director-only, and only registered at
# all when DEBUG is on. ──
if settings.DEBUG:
    from app.core.dependencies import DirectorOnly

    @app.get("/debug/routes")
    async def list_routes(director: DirectorOnly):
        return [
            {"path": r.path, "methods": list(r.methods)}
            for r in app.routes
        ]
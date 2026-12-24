"""The server's own record of who is using the API, so nobody is invisible to the live-metrics page.

Why: the browser tracker (analytics/track) only sees people who load the web app and let its script run. A script that talks to the API
directly, a bot, or someone with an ad-blocker never appeared anywhere. This middleware watches the API itself and records:

  login     every sign-in attempt and how it ended (signed in, wrong password, locked, suspended) with the masked phone number
  action    every state-changing request (buying, funding, withdrawing, saving) with its route and HTTP result
  visit     the first request of each visitor (ip + browser) in half an hour, signed in or not: "someone opened the link"
  presence  one line per signed-in person per minute while they use the app

It is a plain ASGI middleware (no extra copy of the body, no waiting): events go into a bounded in-memory queue and a background task
writes them 200 at a time. If the queue is full an event is dropped. A lost log line is invisible; a slow request is not. Nothing here can
fail, slow or change a request. It never reads or stores request bodies, passwords, PINs or tokens.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
from datetime import datetime, timedelta, timezone

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("monieking.access")

SKIP_PREFIXES = ("/health", "/docs", "/redoc", "/openapi", "/api/v1/analytics/track", "/api/v1/system-health", "/api/v1/maintenance", "/api/v1/seasonal")
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
LOGIN_ROUTE = "/api/v1/auth/login"
VISIT_WINDOW_S = 30 * 60
PRESENCE_WINDOW_S = 60
RETENTION_DAYS = 90
BATCH, WAIT_S, QUEUE_MAX = 200, 2.0, 20000

_queue: "asyncio.Queue[dict]" = asyncio.Queue(maxsize=QUEUE_MAX)
_flusher: "asyncio.Task | None" = None
_seen: dict[str, float] = {}          # fallback de-duplication when Redis is not reachable (per process)


def visitor_key(ip: str | None, ua: str | None) -> str:
    return hashlib.sha1(f"{ip or ''}|{ua or ''}".encode()).hexdigest()[:16]


def mask_phone(p: str | None) -> str | None:
    d = re.sub(r"\D", "", p or "")
    return f"{d[:4]}****{d[-3:]}" if len(d) >= 8 else None


def _header(scope: Scope, name: bytes) -> str | None:
    for k, v in scope.get("headers") or []:
        if k == name:
            return v.decode("latin1")
    return None


async def _first_in_window(key: str, window_s: int) -> bool:
    """True if this key has not been seen for `window_s` seconds. Redis when it answers, otherwise a small per-process memory."""
    try:
        from app.core.redis_client import get_redis
        return bool(await get_redis().set(f"acc:{key}", "1", ex=window_s, nx=True))
    except Exception:  # noqa: BLE001
        now = time.monotonic()
        if len(_seen) > 5000:
            for k in [k for k, t in _seen.items() if now - t > window_s]:
                _seen.pop(k, None)
        last = _seen.get(key)
        if last is not None and now - last < window_s:
            return False
        _seen[key] = now
        return True


def enqueue(ev: dict) -> None:
    global _flusher
    try:
        _queue.put_nowait(ev)
        if _flusher is None or _flusher.done():
            _flusher = asyncio.get_running_loop().create_task(_flush_forever())
    except Exception:  # noqa: BLE001 -- full queue or no loop: drop
        pass


async def _write(batch: list[dict]) -> None:
    from app.core.database import AsyncSessionLocal
    from app.models.access_event import AccessEvent
    try:
        async with AsyncSessionLocal() as db:
            db.add_all([AccessEvent(**b) for b in batch])
            await db.commit()
        return
    except Exception:  # noqa: BLE001 -- e.g. one user id that no longer exists: retry singly so the good rows survive
        pass
    for b in batch:
        try:
            async with AsyncSessionLocal() as db:
                db.add(AccessEvent(**b))
                await db.commit()
        except Exception:  # noqa: BLE001
            try:
                async with AsyncSessionLocal() as db:
                    db.add(AccessEvent(**{**b, "user_id": None}))
                    await db.commit()
            except Exception:  # noqa: BLE001
                log.debug("access event dropped", exc_info=True)


async def _prune() -> None:
    from sqlalchemy import text
    from app.core.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("DELETE FROM access_events WHERE at < :t"), {"t": datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)})
            await db.commit()
    except Exception:  # noqa: BLE001
        log.debug("access event prune failed", exc_info=True)


async def _flush_forever() -> None:
    last_prune = 0.0
    while True:
        try:
            batch = [await asyncio.wait_for(_queue.get(), timeout=WAIT_S * 5)]
        except asyncio.TimeoutError:
            return                                   # idle: the next event starts a new flusher
        await asyncio.sleep(WAIT_S)
        while len(batch) < BATCH and not _queue.empty():
            batch.append(_queue.get_nowait())
        await _write(batch)
        if time.monotonic() - last_prune > 6 * 3600:
            last_prune = time.monotonic()
            await _prune()


class AccessLogMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http" or scope["method"] == "OPTIONS" or not scope["path"].startswith("/api/") or scope["path"].startswith(SKIP_PREFIXES):
            return await self.app(scope, receive, send)
        scope.setdefault("state", {})
        started = time.monotonic()
        status = {"code": 500}

        async def spy_send(msg: Message):
            if msg["type"] == "http.response.start":
                status["code"] = msg["status"]
            await send(msg)

        try:
            await self.app(scope, receive, spy_send)
        finally:
            try:
                await self._record(scope, status["code"], int((time.monotonic() - started) * 1000))
            except Exception:  # noqa: BLE001 -- logging must never break the real request
                log.debug("access log failed", exc_info=True)

    async def _record(self, scope: Scope, code: int, ms: int) -> None:
        state = scope.get("state") or {}
        method = scope["method"]
        path = scope["path"]
        route_obj = scope.get("route")
        route = (getattr(route_obj, "path", None) or path)[:200]
        user = state.get("access_user")
        ip = (scope.get("client") or (None, 0))[0]
        ua = (_header(scope, b"user-agent") or "")[:300]
        vk = visitor_key(ip, ua)
        session = (_header(scope, b"x-monieking-session") or "")[:64] or None

        kind = None
        detail = state.get("access_detail")
        if path == LOGIN_ROUTE and method == "POST":
            kind = "login"
        elif method in MUTATING:
            kind = "action"
        elif user:
            if await _first_in_window(f"p:{user}", PRESENCE_WINDOW_S):
                kind = "presence"
        elif await _first_in_window(f"v:{vk}", VISIT_WINDOW_S):
            kind = "visit"
        if kind is None:
            return
        # A signed-in person's very first request of a visit also counts as a visit, so "opened the link" is never missed.
        enqueue({"at": datetime.now(timezone.utc), "user_id": _uuid(user), "visitor_key": vk, "session_id": session, "ip": ip, "user_agent": ua or None,
                 "method": method, "route": route, "status": code, "duration_ms": ms, "kind": kind, "detail": (detail or None) and str(detail)[:200]})


def _uuid(v):
    import uuid
    try:
        return uuid.UUID(str(v)) if v else None
    except ValueError:
        return None

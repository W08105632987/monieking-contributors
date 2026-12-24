"""The server-side access log: what it records, and that it never gets in a request's way."""
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core import access_log
from app.core.access_log import AccessLogMiddleware, mask_phone, visitor_key


def make_app(sink):
    app = FastAPI()
    app.add_middleware(AccessLogMiddleware)

    @app.post("/api/v1/auth/login")
    async def login():
        raise HTTPException(status_code=401, detail="nope")

    @app.post("/api/v1/wallets/fund")
    async def fund():
        return {"ok": True}

    @app.get("/api/v1/things")
    async def things():
        return {"ok": True}

    @app.get("/health")
    async def health():
        return {"ok": True}

    @app.post("/api/v1/analytics/track")
    async def track():
        return {"ok": True}

    access_log.enqueue = sink.append   # collect instead of writing to a database
    return app


def test_login_attempts_and_actions_are_recorded_with_their_outcome(monkeypatch):
    sink: list = []
    c = TestClient(make_app(sink))
    c.post("/api/v1/auth/login", json={"x": 1}, headers={"user-agent": "UA1", "x-monieking-session": "sess-1"})
    c.post("/api/v1/wallets/fund", json={})
    kinds = [(e["kind"], e["status"], e["route"]) for e in sink]
    assert ("login", 401, "/api/v1/auth/login") in kinds
    assert ("action", 200, "/api/v1/wallets/fund") in kinds
    login = next(e for e in sink if e["kind"] == "login")
    assert login["session_id"] == "sess-1" and login["user_agent"] == "UA1" and login["visitor_key"]


def test_first_visit_is_recorded_once_and_noise_is_skipped(monkeypatch):
    sink: list = []
    access_log._seen.clear()
    monkeypatch.setattr(access_log, "_first_in_window", access_log._first_in_window)

    async def no_redis(key, window):      # force the in-process fallback
        import time
        now = time.monotonic()
        if key in access_log._seen and now - access_log._seen[key] < window:
            return False
        access_log._seen[key] = now
        return True
    monkeypatch.setattr(access_log, "_first_in_window", no_redis)
    c = TestClient(make_app(sink))
    c.get("/api/v1/things", headers={"user-agent": "browserA"})
    c.get("/api/v1/things", headers={"user-agent": "browserA"})
    c.get("/api/v1/things", headers={"user-agent": "browserB"})
    c.get("/health"); c.post("/api/v1/analytics/track", json={})
    visits = [e for e in sink if e["kind"] == "visit"]
    assert len(visits) == 2                      # browserA once, browserB once
    assert not any(e["route"] in ("/health", "/api/v1/analytics/track") for e in sink)


def test_helpers():
    assert mask_phone("08012345678") == "0801****678"
    assert mask_phone("123") is None
    assert visitor_key("1.1.1.1", "UA") == visitor_key("1.1.1.1", "UA") != visitor_key("1.1.1.2", "UA")

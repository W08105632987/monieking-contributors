"""The browser asks permission (a CORS preflight) before sending any request that carries a custom header. If a header the app sends is
missing from the server's allow-list, the request never leaves the phone and the app sees a bare network error. Every custom header the
web app sends must be listed here."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app

WEB_SRC = Path(__file__).resolve().parents[3] / "apps" / "web" / "src"


def _allowed(headers_requested: str) -> int:
    origin = get_settings().cors_origins_list[0]
    r = TestClient(app).options("/api/v1/coop/status", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": headers_requested})
    return r.status_code


def test_officer_acting_headers_pass_the_preflight():
    assert _allowed("x-acting-as,x-customer-present,idempotency-key,content-type") == 200


def test_every_custom_header_the_web_app_sends_is_allowed():
    sent = set()
    for f in WEB_SRC.rglob("*.ts*"):
        if f.name.endswith((".test.ts", ".test.tsx")):
            continue
        sent |= {h.lower() for h in re.findall(r"['\"](X-[A-Za-z-]+|Idempotency-Key)['\"]\s*:", f.read_text(errors="ignore"))}
    assert sent, "expected to find the headers the app sends"
    assert _allowed(",".join(sorted(sent))) == 200, f"a header the app sends is not allowed by the server: {sorted(sent)}"

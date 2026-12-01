"""Static guards for the security hardening (no database or network needed)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _headers(app):
    cfg = json.loads((ROOT / "apps" / app / "vercel.json").read_text())
    return {h["key"]: h["value"] for h in cfg["headers"][0]["headers"]}


def test_frontends_send_the_scanner_headers():
    for app in ("web", "admin"):
        h = _headers(app)
        for key in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy",
                    "Permissions-Policy", "Strict-Transport-Security"):
            assert key in h, (app, key)
        assert h["Access-Control-Allow-Origin"] != "*"          # Vercel's default wildcard is overridden
        csp = h["Content-Security-Policy"]
        assert "script-src 'self'" in csp and "'unsafe-inline'" not in csp.split("style-src")[0]
        assert "'unsafe-eval'" not in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp


def test_no_inline_scripts_so_the_csp_holds():
    for app in ("web", "admin"):
        html = (ROOT / "apps" / app / "index.html").read_text()
        assert "<script>" not in html


def test_backend_is_not_open_cors_and_hides_its_map():
    src = (ROOT / "backend" / "app" / "main.py").read_text()
    assert 'allow_headers=["*"]' not in src
    assert 'openapi_url="/openapi.json" if settings.DEBUG else None' in src

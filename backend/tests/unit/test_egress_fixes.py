"""Guards for the egress fixes (no database needed; runs against an in-memory fake session).

1. Lists / receipts must not download the big encrypted verification columns.
2. The active-billers list is read from the database once a minute, not on every request.
"""
import asyncio

from sqlalchemy import select

from app.services import bill_health_service as H
from app.verification.models import (VerificationLookup, VerificationSlip, lookup_no_blobs, slip_no_blobs)


# ── 1. blobs stay on the server for list-style queries ─────────────────────────
def test_lookup_list_query_does_not_select_blobs():
    sql = str(select(VerificationLookup).options(*lookup_no_blobs()))
    for blob in ("result_enc", "pdf_enc", "photo_enc"):
        assert blob not in sql
    assert "summary" in sql and "status" in sql        # the fields the lists really need are still there


def test_slip_summary_query_does_not_select_pdf():
    sql = str(select(VerificationSlip).options(*slip_no_blobs()))
    assert "pdf_enc" not in sql
    assert "tier" in sql and "purged_at" in sql


def test_normal_queries_still_select_blobs():
    """Opening a result or building a slip PDF must keep working: only the opted-in queries are trimmed."""
    assert "result_enc" in str(select(VerificationLookup))
    assert "pdf_enc" in str(select(VerificationSlip))


# ── 2. billers cache ────────────────────────────────────────────────────────────
class _Res:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeDB:
    def __init__(self, rows):
        self.rows, self.calls = rows, 0

    async def execute(self, stmt):
        self.calls += 1
        return _Res(self.rows)


def test_active_billers_are_cached_for_a_minute():
    H.clear_active_billers_cache()
    db = _FakeDB([("id-1", "MB-1", "MTN", "airtime"), ("id-2", "MB-2", "GLO", "airtime")])
    first = asyncio.run(H._active_biller_rows(db, None))
    second = asyncio.run(H._active_biller_rows(db, None))
    assert db.calls == 1                      # the second call came from memory
    assert first == second and len(first) == 2


def test_cache_expires_and_is_per_category(monkeypatch):
    H.clear_active_billers_cache()
    db = _FakeDB([("id-1", "MB-1", "MTN", "airtime")])
    asyncio.run(H._active_biller_rows(db, None))
    asyncio.run(H._active_biller_rows(db, "airtime"))      # different key -> its own query
    assert db.calls == 2
    monkeypatch.setattr(H, "_ACTIVE_BILLERS_TTL", 0.0)     # expired immediately
    asyncio.run(H._active_biller_rows(db, None))
    assert db.calls == 3
    H.clear_active_billers_cache()

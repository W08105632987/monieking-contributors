"""Replay of the GYKDATASUB incident (30 Nov 2026): their `transactions` table crashed; every history read answered HTTP 200 with a PHP
error page. Purchases piled up for 5+ hours, and once repaired, rows missing from their history could have looked like 'not found'."""
import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.core import bill_messages
from app.models.identity_service import InitiatedBy
from app.integrations.gyk import GykProvider, VtuError, looks_like_platform_fault
from app.models.bill_center import SupplierIncident
from app.models.bill_payment import BillerCategory, BillPaymentRequest, BillPaymentStatus
from app.services import bills_center_service as svc, supplier_health as SH
from tests.scenarios._harness import Env, FakeGyk, FakeMonnify, S

PHP = ("<br /><b>Fatal error</b>: Uncaught mysqli_sql_exception: Table './gyk/transactions' is marked as crashed "
       "and should be repaired in /var/www/api/history.php:41\nStack trace:")


@pytest.fixture(autouse=True)
def _key(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "GYK_API_KEY", "test-key")


def run(test):
    def wrapper(monkeypatch):
        async def go():
            await test(await Env(monkeypatch).start())
        asyncio.run(go())
    wrapper.__name__ = test.__name__
    return wrapper


async def seed_vtu(env):
    c, b = await env.seed(name="MTN", provider="vtu", category=BillerCategory.DATA, price=500_00, product="1GB")
    async with env.Session() as db:
        bl = await db.get(__import__("app.models.bill_payment", fromlist=["Biller"]).Biller, b)
        bl.monnify_biller_id = "vtu:1"
        await db.commit()
    return c, b


async def stuck_purchase(env, c, b, minutes=95):
    env.use(FakeMonnify(), FakeGyk([VtuError("later", ambiguous=True, raw="timeout")], history={"vendStatus": "NOT_FOUND"}))
    r = await env.pay(c, b, amount=None)
    await env.age(r.id, minutes, last_checked_at=None, vend_sent_at=datetime.now(timezone.utc) - timedelta(minutes=minutes))
    return r


def test_php_crash_page_is_recognised_as_a_platform_fault():
    assert looks_like_platform_fault(PHP)
    assert looks_like_platform_fault("<!DOCTYPE html><html>Bad gateway</html>")
    assert not looks_like_platform_fault("Insufficient balance")


def _gyk_returning(status, body):
    class T(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            return httpx.Response(status, text=body)
    return GykProvider(transport=T())


def test_http_200_php_error_page_is_a_fatal_infrastructure_fault_not_a_clean_answer():
    g = _gyk_returning(200, PHP)
    out = asyncio.run(g.find_purchase(phone="08031234567", since=datetime.now(timezone.utc) - timedelta(hours=1), reference="x"))
    assert out is None and g.last_fault is not None and g.last_fault.infra and g.last_fault.fatal


def test_probe_reports_a_crashed_platform_without_buying_anything():
    g = _gyk_returning(200, PHP)
    p = asyncio.run(g.probe())
    assert p["ok"] is False and p["fatal"] is True


def test_history_is_read_once_per_sweep_with_the_cache():
    calls = []
    class T(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            calls.append(1)
            return httpx.Response(200, json={"status": "success", "data": []})
    g = GykProvider(transport=T())
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    for _ in range(5):
        asyncio.run(g.find_purchase(phone="08031234567", since=since, reference="r", cache_seconds=60)) if False else None
    async def five():
        for _ in range(5):
            await g.find_purchase(phone="08031234567", since=since, reference="r", cache_seconds=60)
    asyncio.run(five())
    assert len(calls) == 1


@run
async def test_one_fatal_fault_pauses_the_supplier_and_tags_stuck_purchases(env):
    c, b = await seed_vtu(env)
    r = await stuck_purchase(env, c, b)
    iid = await SH.note_infra_fault("vtu", fatal=True, reason="PHP fatal")
    assert iid is not None and "vtu" in env.down
    row = await env.row(r.id)
    assert row.incident_id == iid and row.needs_review_at is not None
    assert any(a.get("severity") == "critical" for a in env.alerts)


@run
async def test_two_unclear_faults_trip_but_one_does_not(env):
    assert await SH.note_infra_fault("vtu", reason="timeout") is None and "vtu" not in env.down
    assert await SH.note_infra_fault("vtu", reason="timeout") is not None and "vtu" in env.down


@run
async def test_paused_supplier_takes_no_money_before_the_debit(env):
    c, b = await seed_vtu(env)
    await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    g = FakeGyk([]); env.use(FakeMonnify(), g)
    before = await env.balance(c)
    with pytest.raises(Exception):
        await env.pay(c, b, amount=None)
    assert await env.balance(c) == before and g.buy_calls == []


@run
async def test_sustained_probe_failures_keep_it_paused_and_two_clean_probes_reopen(env):
    await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    assert (await SH.record_probe("vtu", {"ok": False, "fatal": True}))["state"] == "paused"
    assert (await SH.record_probe("vtu", {"ok": True, "balance_naira": 5000}))["state"] == "paused"      # one clean probe is not enough
    assert (await SH.record_probe("vtu", {"ok": False}))["state"] == "paused"                          # a failure resets the count
    assert (await SH.record_probe("vtu", {"ok": True, "balance_naira": 5000}))["state"] == "paused"
    out = await SH.record_probe("vtu", {"ok": True, "balance_naira": 5000})
    assert out["state"] == "recovered" and "vtu" not in env.down


@run
async def test_not_found_during_an_incident_is_never_refunded_even_past_24_hours(env):
    c, b = await seed_vtu(env)
    r = await stuck_purchase(env, c, b, minutes=26 * 60)
    await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    res = await env.resolve(r.id)
    assert res.status == BillPaymentStatus.PENDING and await env.credits(c) == []
    assert res.failure_reason == bill_messages.SUPPLIER_INCIDENT


@run
async def test_after_repair_silence_refunds_only_if_history_is_proven_complete(env):
    c, b = await seed_vtu(env)
    r = await stuck_purchase(env, c, b)
    iid = await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    async with env.Session() as db:                     # the incident closed 30 minutes ago; known-delivered rows reappeared
        i = await db.get(SupplierIncident, iid)
        i.closed_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        i.history_lossy = False
        await db.commit()
    env.down.discard("vtu")
    res = await env.resolve(r.id)
    assert res.status == BillPaymentStatus.FAILED and len(await env.credits(c)) == 1


@run
async def test_after_repair_a_lossy_history_keeps_the_money_held(env):
    c, b = await seed_vtu(env)
    r = await stuck_purchase(env, c, b)
    iid = await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    async with env.Session() as db:
        i = await db.get(SupplierIncident, iid)
        i.closed_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        i.history_lossy = True
        await db.commit()
    env.down.discard("vtu")
    res = await env.resolve(r.id)
    assert res.status == BillPaymentStatus.PENDING and await env.credits(c) == []


@run
async def test_incident_hold_cap_is_72_hours_and_then_the_customer_is_refunded(env):
    c, b = await seed_vtu(env)
    r = await stuck_purchase(env, c, b, minutes=73 * 60)
    iid = await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    async with env.Session() as db:
        i = await db.get(SupplierIncident, iid)
        i.closed_at = datetime.now(timezone.utc) - timedelta(minutes=30)
        i.history_lossy = True
        await db.commit()
    env.down.discard("vtu")
    res = await env.resolve(r.id)
    assert res.status == BillPaymentStatus.FAILED and any("deadline" in str(a.get("title", "")) for a in env.alerts)


@run
async def test_completeness_check_marks_history_lossy_when_known_deliveries_are_missing(env):
    c, b = await seed_vtu(env)
    iid = await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    async with env.Session() as db:
        i = await db.get(SupplierIncident, iid)
        i.closed_at = datetime.now(timezone.utc)
        for n in range(3):
            db.add(BillPaymentRequest(customer_id=c, biller_id=b, initiated_by=InitiatedBy.CUSTOMER, status=BillPaymentStatus.COMPLETED, provider="vtu", provider_reference=f"G{n}",
                                      customer_reference="0803", amount_kobo=100_00, idempotency_key=f"k{n}",
                                      vend_sent_at=datetime.now(timezone.utc) - timedelta(minutes=5)))
        await db.commit()

    async def all_present(ref, since): return {"vendStatus": "SUCCESS"}
    async def one_missing(ref, since): return {"vendStatus": "NOT_FOUND"} if ref == "G1" else {"vendStatus": "SUCCESS"}
    assert (await SH.completeness_check("vtu", iid, lookup=all_present))["history_lossy"] is False
    assert (await SH.completeness_check("vtu", iid, lookup=one_missing))["history_lossy"] is True


@run
async def test_bulk_resolve_is_dry_run_by_default_and_never_double_pays(env):
    c, b = await seed_vtu(env)
    r1 = await stuck_purchase(env, c, b)
    iid = await SH.note_infra_fault("vtu", fatal=True, reason="crash")
    director = type("D", (), {"id": uuid.uuid4()})()
    items = [{"id": r1.id, "decision": "refund"}, {"id": uuid.uuid4(), "decision": "refund"}]
    async with env.Session() as db:
        dry = await svc.bulk_resolve(db, iid, director, items, "checked supplier statement")
    assert dry["dry_run"] and dry["summary"].get("would_refund") == 1 and dry["summary"].get("skipped") == 1
    assert (await env.row(r1.id)).status == BillPaymentStatus.PENDING
    async def nolog(*a, **k): return None
    svc.log_action = nolog
    async with env.Session() as db:
        done = await svc.bulk_resolve(db, iid, director, items, "checked supplier statement", dry_run=False)
    assert done["summary"].get("refund") == 1
    async with env.Session() as db:
        again = await svc.bulk_resolve(db, iid, director, items, "checked supplier statement", dry_run=False)
    assert again["summary"].get("refund", 0) == 0 and len(await env.credits(c)) == 1

"""Regression tests for the airtime / data / bills audit (scenarios S01-S16).
Each test is a situation that used to lose a customer's money, double-deliver, or show a raw supplier error."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.core import bill_messages
from app.integrations.gyk import GykProvider, VtuError
from app.integrations.monnify_bills import MonnifyBillsError
from app.models.bill_payment import BillerCategory, BillPaymentStatus
from tests.scenarios._harness import Env, FakeGyk, FakeMonnify, S, provider_router

START = 100_000_00


@pytest.fixture(autouse=True)
def _gyk_key(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "GYK_API_KEY", "test-key")


def run(test):
    """Build an Env, hand it to the async test body, run it."""
    def wrapper(monkeypatch):
        async def go():
            await test(await Env(monkeypatch).start())
        asyncio.run(go())
    wrapper.__name__ = test.__name__
    return wrapper


@run
async def test_s01_happy_path(env):
    c, b = await env.seed(); env.use(FakeMonnify(), FakeGyk())
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.COMPLETED and await env.balance(c) == START - 100_00
    assert r.vend_sent_at is not None


@run
async def test_s02_raw_supplier_error_never_reaches_the_customer(env):
    c, b = await env.seed(); provider_router.vtu_ready = lambda: False
    env.use(FakeMonnify([MonnifyBillsError("Biller product not supported")]), FakeGyk())
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.FAILED and await env.balance(c) == START
    assert "biller" not in r.failure_reason.lower() and "product" not in r.failure_reason.lower()


@run
async def test_s03_failover_to_vtu(env):
    c, b = await env.seed(); g = FakeGyk([{"vendStatus": "SUCCESS", "transactionReference": "GYK9"}])
    env.use(FakeMonnify([MonnifyBillsError("Insufficient float")]), g)
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.COMPLETED and r.provider == "vtu" and r.provider_reference == "GYK9"


@run
async def test_s03b_catalogue_error_fails_over_without_tripping_the_breaker(env):
    tripped = []
    async def note_fail(n): tripped.append(n); return False
    env.mp.setattr(provider_router, "note_failure", note_fail)
    c, b = await env.seed(); g = FakeGyk([{"vendStatus": "SUCCESS", "transactionReference": "GYK1"}])
    env.use(FakeMonnify([MonnifyBillsError("Biller product not supported")]), g)
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.COMPLETED and tripped == []


@run
async def test_s04_unconfirmed_pending_is_refunded_at_the_deadline_not_abandoned(env):
    c, b = await env.seed(); env.use(FakeMonnify([MonnifyBillsError("timeout", retriable=True, ambiguous=True)]), FakeGyk())
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.PENDING and await env.balance(c) == START - 100_00
    await env.age(r.id, 3 * 60, last_checked_at=None)
    assert (await env.resolve(r.id)).status == BillPaymentStatus.PENDING        # still inside the window: never refund early
    row = await env.row(r.id)
    assert row.needs_review_at is not None and row.failure_reason == S.REVIEW_NOTE
    assert any("pending" in str(a).lower() or "review" in str(a).lower() for a in env.alerts)
    await env.age(r.id, 25 * 60)
    out = await env.resolve(r.id)
    assert out.status == BillPaymentStatus.FAILED and await env.balance(c) == START
    await env.resolve(r.id)                                                      # idempotent: no second refund
    assert await env.balance(c) == START and len(await env.credits(c)) == 1


@run
async def test_s04c_sweeper_has_no_age_cutoff(env):
    c, b = await env.seed(); env.use(FakeMonnify([MonnifyBillsError("timeout", retriable=True, ambiguous=True)]), FakeGyk())
    r = await env.pay(c, b)
    await env.age(r.id, 10 * 24 * 60, last_checked_at=None)
    assert (await env.sweep())["checked"] == 1
    assert (await env.row(r.id)).status == BillPaymentStatus.FAILED and await env.balance(c) == START


@run
async def test_s05_in_progress_gets_review_flag_then_deadline(env):
    c, b = await env.seed(); env.use(FakeMonnify([{"vendStatus": "IN_PROGRESS"}], requery=[{"vendStatus": "IN_PROGRESS"}] * 5), FakeGyk())
    r = await env.pay(c, b)
    await env.age(r.id, 600, last_checked_at=None)
    res = await env.resolve(r.id)
    assert res.status == BillPaymentStatus.PENDING and res.needs_review_at is not None


@run
async def test_s06_cannot_reach_supplier_refunds(env):
    c, b = await env.seed(); provider_router.vtu_ready = lambda: False
    env.use(FakeMonnify([MonnifyBillsError("Could not reach Monnify (ConnectError)", retriable=True)]), FakeGyk())
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.FAILED and await env.balance(c) == START


@run
async def test_s07_same_key_never_debits_twice(env):
    c, b = await env.seed(); m = FakeMonnify(); env.use(m, FakeGyk())
    r1 = await env.pay(c, b, idempotency_key="intent-1"); r2 = await env.pay(c, b, idempotency_key="intent-1")
    assert r1.id == r2.id and len(m.vend_calls) == 1 and await env.balance(c) == START - 100_00


@run
async def test_s07b_identical_purchase_without_a_key_is_refused_for_a_minute(env):
    c, b = await env.seed(); m = FakeMonnify(); env.use(m, FakeGyk())
    await env.pay(c, b)
    with pytest.raises(ValueError, match="repeat"):
        await env.pay(c, b)
    assert len(m.vend_calls) == 1


@run
async def test_s08_vtu_success_without_a_known_reference_stays_pending_not_failed(env):
    c, b = await env.seed()
    class T(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            return httpx.Response(200, json={"status": "success", "message": "Airtime sent", "data": {"wallet_balance": "5000"}})
    env.use(FakeMonnify([MonnifyBillsError("Insufficient float")]), GykProvider(transport=T()))
    env.mp.setattr(provider_router, "network_slug", lambda biller: "1", raising=False)
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.PENDING and await env.balance(c) == START - 100_00     # never refunded while it may have been delivered


@run
async def test_s09_vtu_not_found_in_history_is_not_a_failure_before_the_deadline(env):
    c, b = await env.seed(name="MTN", provider="vtu", category=BillerCategory.DATA, price=500_00, product="1GB")
    g = FakeGyk([VtuError("later", ambiguous=True, raw="timeout")], history={"vendStatus": "NOT_FOUND"}); env.use(FakeMonnify(), g)
    async with env.Session() as db:
        bl = await db.get(__import__("app.models.bill_payment", fromlist=["Biller"]).Biller, b); bl.monnify_biller_id = "vtu:1"; await db.commit()
    r = await env.pay(c, b, amount=None)
    await env.age(r.id, 95, last_checked_at=None)
    res = await env.resolve(r.id)
    assert res.status == BillPaymentStatus.PENDING and await env.balance(c) < START
    assert g.find_calls[-1]["amount_naira"] == 500.0                                              # the lookup is amount-aware


def _gyk_with_history(rows):
    captured = {}
    class T(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            body = json.loads(req.content); captured.update(body)
            page = rows[(body["page"] - 1) * body["limit"]: body["page"] * body["limit"]]
            return httpx.Response(200, json={"status": "success", "data": page})
    return GykProvider(transport=T()), captured


def test_s11_history_match_is_reference_first_and_amount_aware():
    tz = timezone(timedelta(hours=1)); t0 = datetime.now(timezone.utc) - timedelta(seconds=30)
    fmt = lambda d: d.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
    a = {"mobile_number": "08031234567", "reference": "RA", "date_time": fmt(t0 + timedelta(seconds=5)), "status": "success", "amount": "100"}
    b = {"mobile_number": "08031234567", "reference": "RB", "date_time": fmt(t0 + timedelta(seconds=6)), "status": "failed", "amount": "1000"}
    p, _ = _gyk_with_history([b, a])
    found = asyncio.run(p.find_purchase(phone="08031234567", since=t0 + timedelta(seconds=3), amount_naira=1000))
    assert found["transactionReference"] == "RB"                                                   # B gets B's row, not A's
    found = asyncio.run(p.find_purchase(phone="08031234567", since=t0 + timedelta(seconds=3), reference="RA"))
    assert found["transactionReference"] == "RA"                                                   # a reference we hold always wins


def test_s11b_history_is_paginated_not_just_the_first_30_rows():
    tz = timezone(timedelta(hours=1)); t0 = datetime.now(timezone.utc) - timedelta(minutes=5)
    fmt = lambda d: d.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
    noise = [{"mobile_number": f"0803000{i:04d}", "reference": f"N{i}", "date_time": fmt(t0 + timedelta(seconds=60)), "status": "success", "amount": "50"} for i in range(150)]
    mine = {"mobile_number": "08031234567", "reference": "MINE", "date_time": fmt(t0 + timedelta(seconds=30)), "status": "success", "amount": "100"}
    p, _ = _gyk_with_history(noise + [mine])
    found = asyncio.run(p.find_purchase(phone="08031234567", since=t0, amount_naira=100))
    assert found and found["transactionReference"] == "MINE"


@run
async def test_s12_phantom_refund_is_dry_run_by_default_and_never_touches_pending(env):
    from app.api.v1.routes import bill_payments as routes
    c, b = await env.seed(); provider_router.vtu_ready = lambda: True
    env.use(FakeMonnify([MonnifyBillsError("Insufficient float")]), FakeGyk([VtuError("later", ambiguous=True, raw="timeout")]))
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.PENDING
    async with env.Session() as db:
        out = await routes.admin_refund_phantom_airtime(user=type("U", (), {"id": 0})(), confirm=True, db=db)
    assert out["refunded_count"] == 0 and (await env.row(r.id)).status == BillPaymentStatus.PENDING


@run
async def test_s13_frozen_wallet_refund_is_held_and_alerted_not_lost(env):
    from sqlalchemy import select
    from app.models.wallet import Wallet
    c, b = await env.seed(); provider_router.vtu_ready = lambda: False
    class FrozenMonnify(FakeMonnify):
        async def vend_bill(self, **kw):
            async with env.Session() as d2:
                w = (await d2.execute(select(Wallet).where(Wallet.owner_id == c))).scalar_one(); w.is_frozen = True; await d2.commit()
            raise MonnifyBillsError("Insufficient float")
    env.use(FrozenMonnify(), FakeGyk())
    r = await env.pay(c, b)
    assert r.status == BillPaymentStatus.PENDING and r.needs_review_at is not None and env.alerts      # money held for a human, not silently lost


@run
async def test_s14_ported_number_is_not_blocked_by_default(env):
    c, b = await env.seed(name="Airtel Nigeria")
    async with env.Session() as db:
        biller = await db.get(__import__("app.models.bill_payment", fromlist=["Biller"]).Biller, b)
        await S._enforce_director_rules(db, biller, "08031234567", 100_00)    # an MTN prefix on Airtel: must not raise


def test_s15_only_allowlisted_text_reaches_customers():
    for raw in ["Biller product not supported", "Product code not found", "Invalid productCode", "Customer account suspended by DISCO",
                "Duplicate vendReference", "Insufficient balance in merchant wallet", "not found in the supplier's history", "Vend failed: ERR_503"]:
        out = bill_messages.failure_text(raw)
        assert out != raw and raw.lower() not in out.lower()
        assert "not charged" not in out.lower()          # never promise "not charged" about a payment we may have taken


@run
async def test_s16_electricity_success_without_token_is_never_refunded(env):
    c, b = await env.seed(category=BillerCategory.ELECTRICITY, name="Abuja Electricity", product="Prepaid")
    env.use(FakeMonnify([{"vendStatus": "SUCCESS", "transactionReference": "E1"}], requery=[{"vendStatus": "SUCCESS", "transactionReference": "E1"}]), FakeGyk())
    r = await env.pay(c, b, phone="45012345678", amount=5000_00)
    await env.age(r.id, 16, last_checked_at=None)
    res = await env.resolve(r.id)
    assert res.status != BillPaymentStatus.FAILED and await env.balance(c) < START

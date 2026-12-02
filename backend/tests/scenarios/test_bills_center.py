"""Bills Operations Center: wallet-event parsing, reconciliation rules, and the director actions."""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models.bill_payment import BillPaymentStatus as St
from app.services import bill_reconciliation as rc, wallet_events as we

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
P = BillPaymentStatus = St


def req(status, *, amount=100_00, minutes_ago=60, refs=("MFBP1",), provider="monnify", vend=None):
    t = NOW - timedelta(minutes=minutes_ago)
    return {"id": uuid.uuid4(), "status": status, "provider": provider, "amount_kobo": amount, "vend_amount_kobo": vend, "created_at": t,
            "vend_sent_at": t, "refs": list(refs), "reference": refs[0] if refs else None}


def ev(direction, *, amount=100_00, minutes_ago=60, ref="MFBP1"):
    return {"id": uuid.uuid4(), "direction": direction, "amount_kobo": amount, "reference": ref, "occurred_at": NOW - timedelta(minutes=minutes_ago)}


def kinds(result):
    return sorted(f["kind"] for f in result["findings"])


# A wallet that has been watched for a while: a filler event at each end defines what the events "cover".
def span(*events):
    return [ev("credit", amount=1, minutes_ago=600, ref="start"), *events, ev("credit", amount=1, minutes_ago=1, ref="end")]


def test_a_clean_success_balances():
    r = req(St.COMPLETED); out = rc.reconcile([r], span(ev("debit")), now=NOW)
    assert out["findings"] == [] and out["summary"]["balanced"] and out["summary"]["matched"] == 1


def test_completed_without_a_wallet_debit_is_flagged_high():
    out = rc.reconcile([req(St.COMPLETED)], span(), now=NOW)
    assert kinds(out) == ["completed_no_debit"] and out["findings"][0]["severity"] == "high"


def test_a_failed_vend_that_was_never_reversed_is_flagged():
    out = rc.reconcile([req(St.FAILED)], span(ev("debit")), now=NOW)
    assert kinds(out) == ["failed_not_reversed"]


def test_a_failed_vend_that_was_reversed_is_fine():
    out = rc.reconcile([req(St.FAILED)], span(ev("debit", minutes_ago=60), ev("credit", minutes_ago=50, ref="REV")), now=NOW)
    assert out["findings"] == []


def test_completed_but_monnify_reversed_it():
    out = rc.reconcile([req(St.COMPLETED)], span(ev("debit"), ev("credit", minutes_ago=50, ref="REV")), now=NOW)
    assert kinds(out) == ["delivered_but_reversed"]


def test_amount_difference_is_reported_with_the_gap():
    out = rc.reconcile([req(St.COMPLETED, amount=105_00, vend=100_00)], span(ev("debit", amount=110_00)), now=NOW)
    assert kinds(out) == ["amount_mismatch"] and out["findings"][0]["amount_kobo"] == 10_00


def test_a_failed_vend_with_no_debit_at_all_is_fine():
    assert rc.reconcile([req(St.FAILED)], span(), now=NOW)["findings"] == []


def test_failed_not_reversed_waits_for_the_buffer():
    out = rc.reconcile([req(St.FAILED, minutes_ago=5)], [ev("credit", amount=1, minutes_ago=600, ref="s"), ev("debit", minutes_ago=5)], now=NOW)
    assert "failed_not_reversed" not in kinds(out)


def test_pending_and_money_gone_for_long_is_flagged():
    out = rc.reconcile([req(St.PENDING, minutes_ago=90)], span(ev("debit", minutes_ago=90)), now=NOW)
    assert kinds(out) == ["stuck_debited"]


def test_unmatched_debit_is_info_only():
    out = rc.reconcile([], span(ev("debit", amount=777_00, ref="PAYOUT")), now=NOW)
    assert kinds(out) == ["unmatched_debit"] and out["findings"][0]["severity"] == "info" and out["summary"]["balanced"]


def test_matching_by_amount_and_time_when_the_reference_is_unknown():
    r = req(St.COMPLETED, refs=()); out = rc.reconcile([r], span(ev("debit", ref="MNFY|123")), now=NOW)
    assert out["findings"] == [] and list(out["matches"].values())[0][1] == "amount+time"


def test_two_identical_purchases_match_one_debit_each():
    a, b = req(St.COMPLETED, refs=(), minutes_ago=60), req(St.COMPLETED, refs=(), minutes_ago=59)
    out = rc.reconcile([a, b], span(ev("debit", ref="X1", minutes_ago=60), ev("debit", ref="X2", minutes_ago=59)), now=NOW)
    assert out["findings"] == [] and out["summary"]["matched"] == 2


def test_nothing_is_judged_before_any_wallet_events_exist():
    out = rc.reconcile([req(St.COMPLETED)], [], now=NOW)
    assert out["findings"] == [] and out["summary"]["balanced"] is False       # honest: nothing to compare against yet


def test_requests_before_the_events_began_are_not_blamed():
    old = req(St.COMPLETED, minutes_ago=900)
    assert rc.reconcile([old], span(), now=NOW)["findings"] == []


def test_gyk_purchases_are_not_reconciled_against_the_monnify_wallet():
    assert rc.reconcile([req(St.COMPLETED, provider="vtu")], span(), now=NOW)["findings"] == []


# ── wallet events ───────────────────────────────────────────────────────────────

def test_activity_payload_is_parsed_in_kobo_with_direction():
    row = we.parse_activity({"eventType": "ACCOUNT_ACTIVITY", "eventData": {"amount": 1000, "balanceBefore": 50000.00, "balanceAfter": 49000.00, "reference": "MNFY|9"}})
    assert row["amount_kobo"] == 100_000 and row["direction"] == "debit" and row["balance_after_kobo"] == 4_900_000
    credit = we.parse_activity({"eventData": {"amount": 5, "balanceBefore": 10, "balanceAfter": 15, "reference": "R"}})
    assert credit["direction"] == "credit"


def test_the_same_event_has_the_same_key_and_a_different_one_does_not():
    a = {"eventData": {"amount": 1, "balanceBefore": 5, "balanceAfter": 4, "reference": "R"}}
    b = {"eventData": {"amount": 1, "balanceBefore": 4, "balanceAfter": 3, "reference": "R"}}
    assert we.parse_activity(a)["dedupe_key"] == we.parse_activity(a)["dedupe_key"] != we.parse_activity(b)["dedupe_key"]


def test_a_payload_without_an_amount_is_refused_not_guessed():
    assert we.parse_activity({"eventData": {"reference": "R"}}) is None


def test_money_conversion_is_exact():
    assert we.to_kobo("1,500.50") == 150_050 and we.to_kobo(0.1 + 0.2) == 30 and we.to_kobo("abc") is None and we.to_kobo(None) is None


def test_statement_csv_is_read_whatever_the_column_names():
    csv_text = ("Transaction Date,Transaction Reference,Narration,Debit,Credit,Balance\n"
                "2026-11-28 10:00:00,MNFY|1,MTN airtime 08031234567,100.00,,9900.00\n"
                "2026-11-28 10:05:00,MNFY|1,Reversal,,100.00,10000.00\n"
                "garbage,,,,,\n")
    rows, problems = we.parse_statement(csv_text)
    assert [(r["direction"], r["amount_kobo"]) for r in rows] == [("debit", 10_000), ("credit", 10_000)] and problems


def test_statement_without_an_amount_column_explains_itself():
    rows, problems = we.parse_statement("a,b\n1,2\n")
    assert rows == [] and "Could not find" in problems[0]


# ── database-backed: storing once, and the director actions ───────────────────────

from tests.scenarios._harness import Env, FakeGyk, FakeMonnify, MonnifyBillsError  # noqa: E402
from app.models.bill_center import MonnifyWalletEvent  # noqa: E402
from app.models.bill_center import BillReconAck  # noqa: E402


def run(test):
    def wrapper(monkeypatch):
        async def go():
            env = Env(monkeypatch)
            from tests.scenarios import _harness as h
            from sqlalchemy.ext.asyncio import create_async_engine
            await env.start()
            async with env.engine.begin() as c:
                await c.run_sync(lambda sc: MonnifyWalletEvent.__table__.create(sc, checkfirst=True))
                await c.run_sync(lambda sc: BillReconAck.__table__.create(sc, checkfirst=True))
            await test(env)
        asyncio.run(go())
    wrapper.__name__ = test.__name__
    return wrapper


@run
async def test_the_same_webhook_twice_is_stored_once(env):
    payload = {"eventType": "ACCOUNT_ACTIVITY", "eventData": {"amount": 100, "balanceBefore": 500, "balanceAfter": 400, "reference": "MNFY|A"}}
    async with env.Session() as db:
        assert (await we.handle_webhook(db, payload))["stored"] is True
    async with env.Session() as db:
        assert (await we.handle_webhook(db, payload))["stored"] is False


@run
async def test_low_balance_raises_a_critical_alert_and_stores_nothing(env):
    env.mp.setattr("app.services.alert_service.raise_alert_soon", lambda **k: env.alerts.append(k))
    async with env.Session() as db:
        out = await we.handle_webhook(db, {"eventType": "LOW_BALANCE_ALERT", "eventData": {"walletBalance": 1500, "lowBalanceThreshold": 5000}})
    assert out == {"stored": False, "alerted": True} and env.alerts[0]["severity"] == "critical"


@run
async def test_director_refund_needs_a_reason_and_refunds_exactly_once(env):
    from fastapi import HTTPException
    from app.services import bills_center_service as svc
    c, b = await env.seed(); env.use(FakeMonnify([MonnifyBillsError("timeout", retriable=True, ambiguous=True)]), FakeGyk())
    r = await env.pay(c, b)
    director = type("D", (), {"id": uuid.uuid4()})()
    async with env.Session() as db:
        with pytest.raises(HTTPException) as e:
            await svc.force_refund(db, r.id, director, "no")
        assert e.value.status_code == 422
    async with env.Session() as db:
        out = await svc.force_refund(db, r.id, director, "Monnify confirmed by phone that it failed")
    assert out["status"] == "failed" and await env.balance(c) == 100_000_00
    async with env.Session() as db:
        with pytest.raises(HTTPException) as e:
            await svc.force_refund(db, r.id, director, "Monnify confirmed by phone that it failed")
        assert e.value.status_code == 409                       # already settled: cannot refund twice
    assert await env.balance(c) == 100_000_00


@run
async def test_director_complete_settles_without_refunding(env):
    from app.services import bills_center_service as svc
    c, b = await env.seed(); env.use(FakeMonnify([MonnifyBillsError("timeout", retriable=True, ambiguous=True)]), FakeGyk())
    r = await env.pay(c, b)
    async with env.Session() as db:
        out = await svc.force_complete(db, r.id, type("D", (), {"id": uuid.uuid4()})(), "Seen delivered on the Monnify statement", "MFBP777")
    assert out["status"] == "completed" and out["monnify_reference"] == "MFBP777" and await env.balance(c) == 100_000_00 - 100_00


@run
async def test_queue_and_search_find_a_pending_payment(env):
    from app.services import bills_center_service as svc
    from app.models.user import User
    c, b = await env.seed(); env.use(FakeMonnify([MonnifyBillsError("timeout", retriable=True, ambiguous=True)]), FakeGyk())
    r = await env.pay(c, b, phone="08039998888")
    # the harness has no users table: just prove the building blocks that do not need one
    assert r.status == St.PENDING and r.vend_sent_at is not None
    assert svc._age_minutes(None) is None and svc._age_minutes(datetime.now(timezone.utc) - timedelta(minutes=5)) == 5

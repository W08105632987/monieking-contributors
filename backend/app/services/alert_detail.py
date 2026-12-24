"""What a director sees when they open ONE alert: a plain explanation (what it means, why it matters, what to do), the actual evidence
(the accounts, payments or rows the alert is about), and the actions that can settle it (re-check now, confirm, resolve).

Alerts are raised all over the code base with a free-form `detail`; this module turns each kind into a readable page. A kind it does not
know still gets a sensible page (the generic guide for its category plus every detail field), so a new alert never shows up blank.
Nothing here changes money. The only write is stamping a payment as settled after a director confirms it, and that is audited.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.system_alert import SystemAlert
from app.models.user import User

logger = logging.getLogger("monieking.alert_detail")

# ── plain-language guides ────────────────────────────────────────────────
GUIDES: dict[str, dict] = {
    "health:fraud": {
        "title": "Suspicious patterns across accounts",
        "what": "The monitor found accounts behaving in a way a normal customer rarely does: several accounts sharing one bank account number, one account requesting many withdrawals within an hour, or one account buying bills in a burst.",
        "why": "Shared bank accounts are the classic sign of one person running many accounts (for bonuses, or to hide who gets paid). Bursts and fast repeated withdrawals can be scripts or a compromised account.",
        "do": ["Open each account below and look at its history.", "If the accounts are family or a shop sharing one bank account, it is fine: mark the alert resolved.",
               "If they look like one person, or the activity is unexplained, freeze the accounts from the customer page and call them.", "Nothing is blocked automatically by this alert."],
    },
    "health:integrity": {
        "title": "Possible damaged money records",
        "what": "A cheap safety check found records that should never exist: a wallet below zero, a completed bill with no completion time, a paid withdrawal with no processed time, or two bills sharing one Monnify reference.",
        "why": "These usually mean a step stopped half-way, so a balance or a record may be wrong.",
        "do": ["Look at the rows listed below.", "Compare each with the customer's wallet history.", "Fix or reverse the entry, then press Re-check now."],
    },
    "monnify-late-settlement": {
        "title": "Monnify payments not yet confirmed as settled",
        "what": "These customer payments came in through Monnify, and by now Monnify should have paid them into our Monnify wallet. We have not received Monnify's own settlement notice for them, so they are listed here as late.",
        "why": "If the money really has not been paid out, the wallet that pays bills and withdrawals can run short. If it was paid and only our notice is missing, this alert is a false alarm.",
        "do": ["Press Re-check with Monnify. We ask Monnify about each payment and clear the ones it reports as settled.",
               "For the rest, compare with your Monnify settlement statement. If they are on it, press Mark as settled.",
               "If the diagnosis below says we receive no settlement notices at all, fix the Monnify webhook setting, then every payment will confirm by itself."],
    },
    "bills-recon-high": {
        "title": "Bill payments that do not match the Monnify wallet",
        "what": "The daily bill reconciliation found payments where our records and the Monnify wallet disagree by a meaningful amount.",
        "why": "Either a customer was charged and not served, or the wallet paid for something we have no record of.",
        "do": ["Open Bills Center and go to Reconcile.", "Resolve each finding (refund, retry, or acknowledge).", "Press Re-check now."],
    },
}
CATEGORY_GUIDES = {
    "security": {"title": "Security event", "what": "Something that looks like abuse or an attack was noticed.", "why": "Repeated wrong logins, blocked requests or bad webhook signatures can be someone probing the app.",
                 "do": ["Read the details below.", "If it keeps repeating from one source, block it at your host/firewall.", "Mark resolved when you are satisfied."]},
    "fraud": {"title": "Possible fraud", "what": "A money event or pattern was flagged for a human to look at.", "why": "Every manual funding and every unusual pattern is reviewed so nothing slips through.",
              "do": ["Open the customer or transaction named below.", "Confirm it was expected.", "Mark resolved, or freeze the account if it was not."]},
    "provider": {"title": "A provider needs attention", "what": "A service we depend on (Monnify, the airtime supplier) reported a problem or a low balance.", "why": "Customers cannot buy or withdraw while a provider is down or its wallet is empty.",
                 "do": ["Open the provider's dashboard.", "Top up or wait for recovery.", "The alert clears by itself when it recovers."]},
    "bills": {"title": "Bills service", "what": "A bills or airtime request needs a human look.", "why": "A purchase may be stuck or priced below cost.", "do": ["Open Bills Center.", "Check the request named below."]},
    "health": {"title": "System health", "what": "One of the automatic health checks is not healthy.", "why": "It can slow or stop parts of the app.", "do": ["Read the check message below.", "Press Re-check now once you have fixed it."]},
}
DEFAULT_GUIDE = {"title": "System alert", "what": "The system raised this alert.", "why": "It was judged worth a human's attention.", "do": ["Read the details below.", "Press Acknowledge when you are on it, and Resolve when it is dealt with."]}


def guide_for(a: SystemAlert) -> dict:
    key = a.dedupe_key or ""
    for k, g in GUIDES.items():
        if key == k:
            return g
    if key.startswith("sig:lockout"):
        return {"title": "Accounts locked after wrong attempts", "what": "An account was locked after too many wrong passwords or PINs.", "why": "It is either a customer who forgot, or someone guessing.",
                "do": ["If the owner is calling, unlock them from their customer page.", "If many different accounts lock, someone may be guessing: check the source below."]}
    if key.startswith("sig:webhook_bad_signature"):
        return {"title": "A fake payment notice was rejected", "what": "Something posted to our payment webhook without a valid Monnify signature, so we ignored it.", "why": "Someone may be trying to fake a payment. Nothing was credited.",
                "do": ["No money moved.", "If it repeats, note the source address below and block it at your host."]}
    return CATEGORY_GUIDES.get(a.category, DEFAULT_GUIDE)


# ── evidence ────────────────────────────────────────────────────────────
def kv(title: str, d: dict) -> dict:
    return {"kind": "kv", "title": title, "rows": [{"k": str(k).replace("_", " "), "v": v if isinstance(v, (str, int, float, bool)) or v is None else str(v)} for k, v in (d or {}).items()]}


def _person(u: User | None, uid=None) -> dict:
    if u is None:
        return {"label": f"User {str(uid)[:8]}", "sub": "not found", "href": None}
    return {"label": u.full_name, "sub": f"{u.role.value} · {u.phone_number}", "href": f"/director/customers/{u.id}" if u.role.value == "customer" else None}


async def _fraud(db: AsyncSession) -> list[dict]:
    from app.models.bill_payment import BillPaymentRequest
    from app.models.withdrawal import Withdrawal
    now = datetime.now(timezone.utc)
    out: list[dict] = []
    shared = (await db.execute(select(User.account_number, func.count()).where(User.account_number.is_not(None)).group_by(User.account_number).having(func.count() >= 3).limit(20))).all()
    if shared:
        groups = []
        for acct, n in shared:
            users = (await db.execute(select(User).where(User.account_number == acct).order_by(User.created_at))).scalars().all()
            groups.append({"title": f"Bank account ending {str(acct)[-4:]} ({users[0].bank_name or 'bank'}) is on {n} accounts", "note": "Account holder: " + (users[0].account_name or "unknown"),
                           "items": [{**_person(u), "extra": f"joined {u.created_at:%d %b %Y}"} for u in users]})
        out.append({"kind": "groups", "title": "Accounts sharing one bank account", "groups": groups})
    vel = (await db.execute(select(Withdrawal.customer_id, func.count()).where(Withdrawal.requested_at >= now - timedelta(hours=1)).group_by(Withdrawal.customer_id).having(func.count() >= 4).limit(20))).all()
    if vel:
        items = []
        for uid, n in vel:
            items.append({**_person(await db.get(User, uid), uid), "extra": f"{n} withdrawals in the last hour"})
        out.append({"kind": "groups", "title": "Many withdrawals in an hour", "groups": [{"title": "Accounts", "note": "", "items": items}]})
    burst = (await db.execute(select(BillPaymentRequest.customer_id, func.count()).where(BillPaymentRequest.created_at >= now - timedelta(minutes=10)).group_by(BillPaymentRequest.customer_id).having(func.count() >= 10).limit(20))).all()
    if burst:
        items = [{**_person(await db.get(User, uid), uid), "extra": f"{n} bill purchases in 10 minutes"} for uid, n in burst]
        out.append({"kind": "groups", "title": "Bill purchase bursts", "groups": [{"title": "Accounts", "note": "", "items": items}]})
    if not out:
        out.append({"kind": "note", "title": "Right now", "text": "Nothing matches these patterns at the moment. The alert will clear by itself on the next check, or press Re-check now."})
    return out


async def _integrity(db: AsyncSession) -> list[dict]:
    from app.models.bill_payment import BillPaymentRequest, BillPaymentStatus
    from app.models.wallet import Wallet
    from app.models.withdrawal import Withdrawal, WithdrawalStatus
    out: list[dict] = []
    neg = (await db.execute(select(Wallet).where(Wallet.balance_kobo < 0).limit(30))).scalars().all()
    if neg:
        items = []
        for w in neg:
            items.append({**_person(await db.get(User, w.owner_id), w.owner_id), "extra": f"balance ₦{w.balance_kobo / 100:,.2f}"})
        out.append({"kind": "groups", "title": "Wallets below zero", "groups": [{"title": "Accounts", "note": "", "items": items}]})
    bills = (await db.execute(select(BillPaymentRequest).where(BillPaymentRequest.status == BillPaymentStatus.COMPLETED, BillPaymentRequest.completed_at.is_(None)).limit(30))).scalars().all()
    if bills:
        out.append({"kind": "table", "title": "Completed bills with no completion time", "columns": ["Reference", "Created"], "rows": [[str(b.id)[:8], f"{b.created_at:%d %b %Y %H:%M}"] for b in bills]})
    wds = (await db.execute(select(Withdrawal).where(Withdrawal.status == WithdrawalStatus.PAID, Withdrawal.processed_at.is_(None)).limit(30))).scalars().all()
    if wds:
        out.append({"kind": "table", "title": "Paid withdrawals with no processed time", "columns": ["Withdrawal", "Amount"], "rows": [[str(w.id)[:8], f"₦{w.requested_amount_kobo / 100:,.2f}"] for w in wds]})
    if not out:
        out.append({"kind": "note", "title": "Right now", "text": "No damaged rows found at the moment. Press Re-check now to clear this alert."})
    return out


async def settlement_diagnosis(db: AsyncSession) -> dict:
    """Do Monnify's settlement notices actually reach us? The most common reason for a false 'late' list is that they do not."""
    try:
        since = datetime.now(timezone.utc) - timedelta(days=30)
        n30, last = (await db.execute(text("SELECT count(*), max(settled_at) FROM monnify_settlements WHERE settled_at >= :s"), {"s": since})).one()
        n7 = (await db.execute(text("SELECT count(*) FROM monnify_settlements WHERE settled_at >= :s"), {"s": datetime.now(timezone.utc) - timedelta(days=7)})).scalar() or 0
        total, confirmed = (await db.execute(text("SELECT count(*), count(settled_at) FROM funding_records WHERE created_at >= :s"), {"s": since})).one()
        return {"notices_30d": int(n30 or 0), "notices_7d": int(n7), "last_notice": last, "fundings_30d": int(total or 0), "confirmed_30d": int(confirmed or 0)}
    except Exception as e:  # noqa: BLE001 -- migration 079 not applied, etc.
        logger.warning("settlement diagnosis failed: %r", e)
        return {}


async def _settlement(db: AsyncSession) -> list[dict]:
    from app.services import monnify_center_service as mc
    pos = await mc.settlement_position(db, late_limit=200)
    d = await settlement_diagnosis(db)
    out: list[dict] = []
    if d:
        if d["notices_30d"] == 0:
            verdict = "Monnify has sent us NO settlement notices in 30 days. In your Monnify dashboard, open Developer, then Webhook URLs, and make sure the Settlement event points to this app's webhook. Until then every payment will look late, so this alert cannot be trusted."
        elif d["fundings_30d"] and d["confirmed_30d"] < d["fundings_30d"] * 0.8:
            verdict = "Notices arrive, but they do not cover most payments. The payment references in Monnify's notices may not match ours. Press Re-check with Monnify to confirm them one by one."
        else:
            verdict = "Notices are arriving normally. The payments below are the few they have not covered yet."
        out.append({"kind": "kv", "title": "Are Monnify's settlement notices reaching us?", "rows": [
            {"k": "notices in the last 7 days", "v": d["notices_7d"]}, {"k": "notices in the last 30 days", "v": d["notices_30d"]},
            {"k": "last notice", "v": f"{d['last_notice']:%d %b %Y %H:%M}" if d["last_notice"] else "never"},
            {"k": "payments in 30 days / confirmed by Monnify", "v": f"{d['fundings_30d']} / {d['confirmed_30d']}"}], "note": verdict})
    out.append({"kind": "table", "title": f"{pos['late_count']} payment(s) not confirmed (₦{pos['late_kobo'] / 100:,.2f})",
                "columns": ["Reference", "Paid on", "Expected", "Amount"], "key": "reference",
                "rows": [[i["reference"], i["paid_on"], i["expected_on"], f"₦{i['amount_kobo'] / 100:,.2f}"] for i in pos["late_items"]],
                "note": pos.get("note")})
    return out


async def _recon(db: AsyncSession, a: SystemAlert) -> list[dict]:
    return [kv("Details", a.detail or {}), {"kind": "link", "title": "Where to fix it", "label": "Open Bills Center", "href": "/director/bills-center"}]


async def evidence(db: AsyncSession, a: SystemAlert) -> list[dict]:
    key = a.dedupe_key or ""
    try:
        if key == "health:fraud":
            return await _fraud(db)
        if key == "health:integrity":
            return await _integrity(db)
        if key == "monnify-late-settlement":
            return await _settlement(db)
        if key == "bills-recon-high":
            return await _recon(db, a)
    except Exception as e:  # noqa: BLE001 -- the page must still open if the evidence query fails
        logger.warning("alert evidence failed for %s: %r", key, e)
        await db.rollback()
        return [{"kind": "note", "title": "Could not load the evidence", "text": "The details could not be loaded right now. The raw details are below."}, kv("Raw details", a.detail or {})]
    return [kv("Details", a.detail or {})] if a.detail else []


def actions_for(a: SystemAlert) -> list[dict]:
    key = a.dedupe_key or ""
    acts: list[dict] = []
    if key == "monnify-late-settlement":
        acts.append({"key": "recheck_settlements", "label": "Re-check with Monnify", "primary": True, "hint": "Asks Monnify about each payment and clears the ones it reports settled."})
        acts.append({"key": "confirm_settled", "label": "Mark as settled", "needs_selection": True, "hint": "Only after you saw them on your Monnify settlement statement."})
    elif key.startswith("health:") or key == "bills-recon-high":
        acts.append({"key": "recheck", "label": "Re-check now", "primary": True, "hint": "Runs the check again and clears this alert if it is fine."})
    return acts


# ── actions ─────────────────────────────────────────────────────────────
def _settle_evidence(body: dict) -> str | None:
    """Monnify's own transaction record sometimes carries a settlement date. If it does, that is proof it was paid out."""
    for k, v in (body or {}).items():
        lk = str(k).lower()
        if "settle" in lk and any(w in lk for w in ("date", "time", "on")) and v not in (None, "", False):
            return str(v)
    return None


async def recheck_settlements(db: AsyncSession, actor: User) -> dict:
    from app.integrations.monnify import get_payment_provider
    from app.services import monnify_center_service as mc
    pos = await mc.settlement_position(db, late_limit=25)
    provider = get_payment_provider()
    results, auto = [], []
    for item in pos["late_items"]:
        ref = item["reference"]
        ev = await provider.get_transaction(ref)
        if ev is None:
            results.append({"reference": ref, "verdict": "unreachable", "text": "Monnify did not answer for this one. Try again in a moment."})
            continue
        raw = ev.raw or {}
        proof = _settle_evidence(raw)
        status = (ev.status or "").upper()
        if proof:
            auto.append(ref)
            results.append({"reference": ref, "verdict": "settled", "text": f"Monnify says it was settled ({proof})."})
        elif status in ("PAID", "OVERPAID", "PARTIALLY_PAID"):
            results.append({"reference": ref, "verdict": "received", "text": f"Monnify confirms the payment was received ({status}). It does not say if it has been paid out yet."})
        else:
            results.append({"reference": ref, "verdict": "not_paid", "text": f"Monnify shows this payment as {status or 'unknown'}."})
    marked = await _mark_settled(db, auto, f"monnify-lookup:{actor.id}") if auto else 0
    await db.commit()
    await _refresh_settlement_alert()
    return {"checked": len(results), "cleared": marked, "results": results}


async def _mark_settled(db: AsyncSession, refs: list[str], tag: str) -> int:
    if not refs:
        return 0
    res = await db.execute(text("UPDATE funding_records SET settled_at = now(), settlement_reference = :tag WHERE reference = ANY(:refs) AND settled_at IS NULL"), {"tag": tag[:100], "refs": refs})
    return int(res.rowcount or 0)


async def confirm_settled(db: AsyncSession, actor: User, refs: list[str]) -> dict:
    from app.utils.audit import log_action
    refs = [r for r in {str(x).strip() for x in refs} if r][:200]
    n = await _mark_settled(db, refs, f"manual:{actor.id}")
    await log_action(db, actor_id=actor.id, action="monnify.settlement_confirmed_manually", entity_type="funding_records", entity_id="bulk", new_value={"count": n, "references": refs[:50]})
    await db.commit()
    await _refresh_settlement_alert()
    return {"confirmed": n}


async def _refresh_settlement_alert() -> None:
    try:
        from app.tasks.funds_watch import _watch_settlement
        await _watch_settlement()
    except Exception as e:  # noqa: BLE001
        logger.warning("settlement alert refresh failed: %r", e)


async def recheck_generic(db: AsyncSession, a: SystemAlert) -> dict:
    key = a.dedupe_key or ""
    if key.startswith("health:"):
        from app.services import health_service as svc
        results = await svc.run_all_checks(db)
        name = key.split(":", 1)[1]
        mine = next((r for r in results if r.get("check_name") == name), None)
        return {"status": (mine or {}).get("status"), "message": (mine or {}).get("message")}
    if key == "bills-recon-high":
        from app.tasks.bill_recon import _run
        return {"result": await _run(False)}
    return {}

"""Who is using MonieKing, and what each person actually did.

Two views for the director's live-metrics page:
  people()    one row per person (or per anonymous visitor): signed in or not, logins and failed logins, pages, purchases, last seen.
  activity()  everything one person did, newest first, with plain-language insights ("opened Airtime & Data 3 times but bought nothing",
              "tried to buy data: FAILED").

Sources: the browser tracker (analytics_events: pages and clicks), the server's own access log (access_events: logins, actions, visits, presence;
see core/access_log.py) and the real records (bill payments, wallet transactions, withdrawals). The server's log is what makes this complete:
it sees people the browser tracker never does (scripts, blockers). Read-only. Keys: "u:<user id>", "s:<session id>", "v:<visitor key>".
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User

LAGOS = timezone(timedelta(hours=1))
RANGE_DAYS = {"today": 0, "7d": 7, "30d": 30}
SERVICE_PAGES = {
    "/customer/airtime-data": "Airtime & Data", "/customer/bill-payments": "Bill payments", "/customer/education-payments": "Education payments",
    "/customer/airtime-to-cash": "Airtime to cash", "/customer/cards": "Contribution cards", "/customer/wallet": "Wallet",
}
BUYING_PAGES = {"/customer/airtime-data", "/customer/bill-payments", "/customer/education-payments"}


def bounds(rng: str) -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    if rng == "today":
        start = datetime.combine(now.astimezone(LAGOS).date(), datetime.min.time(), tzinfo=LAGOS).astimezone(timezone.utc)
    else:
        start = now - timedelta(days=RANGE_DAYS.get(rng, 7))
    return start, now + timedelta(minutes=1)


def _iso(d) -> str | None:
    return d.isoformat() if d else None


async def _aliases(db: AsyncSession, a: datetime, b: datetime) -> dict[str, str]:
    """An anonymous browser session that later signed in is the same person: map s:<session> to u:<user>."""
    rows = (await db.execute(text(
        "SELECT DISTINCT session_id, user_id::text FROM access_events WHERE session_id IS NOT NULL AND user_id IS NOT NULL AND at >= :a AND at < :b "
        "UNION SELECT DISTINCT session_id, user_id::text FROM analytics_events WHERE user_id IS NOT NULL AND created_at >= :a AND created_at < :b"), {"a": a, "b": b})).all()
    return {f"s:{s}": f"u:{u}" for s, u in rows}


async def people(db: AsyncSession, rng: str = "today", q: str | None = None, limit: int = 150) -> dict:
    a, b = bounds(rng)
    alias = await _aliases(db, a, b)
    acc = (await db.execute(text(
        "SELECT CASE WHEN user_id IS NOT NULL THEN 'u:'||user_id::text WHEN session_id IS NOT NULL THEN 's:'||session_id ELSE 'v:'||visitor_key END AS k, "
        "count(*) FILTER (WHERE kind='login' AND status BETWEEN 200 AND 299) AS ok, count(*) FILTER (WHERE kind='login' AND status >= 400) AS bad, "
        "count(*) FILTER (WHERE kind='action') AS actions, count(*) FILTER (WHERE kind='action' AND status >= 400) AS failed, "
        "min(at) AS first, max(at) AS last, max(ip) AS ip, max(user_agent) AS ua "
        "FROM access_events WHERE at >= :a AND at < :b GROUP BY 1"), {"a": a, "b": b})).all()
    web = (await db.execute(text(
        "SELECT CASE WHEN user_id IS NOT NULL THEN 'u:'||user_id::text ELSE 's:'||session_id END AS k, "
        "count(*) FILTER (WHERE event_type='pageview') AS pages, count(*) FILTER (WHERE event_type='click') AS clicks, min(created_at) AS first, max(created_at) AS last "
        "FROM analytics_events WHERE created_at >= :a AND created_at < :b GROUP BY 1"), {"a": a, "b": b})).all()
    buys = (await db.execute(text(
        "SELECT customer_id::text, count(*) FILTER (WHERE status='completed') AS ok, count(*) FILTER (WHERE status='failed') AS failed, "
        "count(*) FILTER (WHERE status IN ('pending','pending_validation','validated')) AS pending "
        "FROM bill_payment_requests WHERE created_at >= :a AND created_at < :b GROUP BY 1"), {"a": a, "b": b})).all()
    buy = {f"u:{r[0]}": r for r in buys}

    rows: dict[str, dict] = {}

    def row(k: str) -> dict:
        k = alias.get(k, k)
        return rows.setdefault(k, {"key": k, "logins_ok": 0, "logins_failed": 0, "actions": 0, "failed_actions": 0, "pages": 0, "clicks": 0,
                                   "first": None, "last": None, "ip": None, "device": None})

    def span(r: dict, first, last):
        r["first"] = min(filter(None, [r["first"], first])) if first else r["first"]
        r["last"] = max(filter(None, [r["last"], last])) if last else r["last"]

    for k, ok, bad, actions, failed, first, last, ip, ua in acc:
        r = row(k); r["logins_ok"] += ok; r["logins_failed"] += bad; r["actions"] += actions; r["failed_actions"] += failed
        r["ip"], r["device"] = r["ip"] or ip, r["device"] or ua; span(r, first, last)
    for k, pages, clicks, first, last in web:
        r = row(k); r["pages"] += pages; r["clicks"] += clicks; span(r, first, last)

    uids = [uuid.UUID(k[2:]) for k in rows if k.startswith("u:")]
    users = {u.id: u for u in (await db.execute(select(User).where(User.id.in_(uids)))).scalars().all()} if uids else {}
    out = []
    needle = (q or "").strip().lower()
    for k, r in rows.items():
        u = users.get(uuid.UUID(k[2:])) if k.startswith("u:") else None
        p = buy.get(k)
        item = {**r, "first": _iso(r["first"]), "last": _iso(r["last"]), "registered": u is not None,
                "name": u.full_name if u else ("Signed-out visitor" if not r["logins_ok"] else "Unknown"), "phone": u.phone_number if u else None,
                "role": u.role.value if u else "visitor", "purchases_ok": p[1] if p else 0, "purchases_failed": p[2] if p else 0, "purchases_pending": p[3] if p else 0}
        item["flag"] = ("many failed sign-ins" if r["logins_failed"] >= 5 else "failed purchases" if item["purchases_failed"] >= 2 else
                        "server activity but never opened the app" if (r["actions"] and not r["pages"] and not r["clicks"]) else None)
        hay = f"{item['name']} {item['phone'] or ''} {item['ip'] or ''}".lower()
        if needle and needle not in hay:
            continue
        out.append(item)
    out.sort(key=lambda x: x["last"] or "", reverse=True)
    return {"range": rng, "total": len(out), "signed_in": sum(1 for x in out if x["registered"]), "visitors": sum(1 for x in out if not x["registered"]),
            "failed_logins": sum(x["logins_failed"] for x in out), "people": out[:limit]}


def _event(at, kind: str, title: str, sub: str | None = None, tone: str = "info", amount: int | None = None) -> dict:
    return {"at": _iso(at), "kind": kind, "title": title, "sub": sub, "tone": tone, "amount_kobo": amount}


async def activity(db: AsyncSession, key: str, rng: str = "7d") -> dict:
    a, b = bounds(rng)
    alias = await _aliases(db, a, b)
    uid: uuid.UUID | None = None
    sessions: set[str] = set()
    vkey: str | None = None
    if key.startswith("u:"):
        uid = uuid.UUID(key[2:])
        sessions = {s[2:] for s, u in alias.items() if u == key}
    elif key.startswith("s:"):
        sessions = {key[2:]}
        mapped = alias.get(key)
        if mapped:
            uid = uuid.UUID(mapped[2:])
            sessions |= {s[2:] for s, u in alias.items() if u == mapped}
    elif key.startswith("v:"):
        vkey = key[2:]
    else:
        raise ValueError("bad key")
    user = await db.get(User, uid) if uid else None

    def acc_where() -> tuple[str, dict]:
        conds, p = [], {"a": a, "b": b}
        if uid: conds.append("user_id = :uid"); p["uid"] = uid
        if sessions: conds.append("session_id = ANY(:ss)"); p["ss"] = list(sessions)
        if vkey: conds.append("visitor_key = :vk"); p["vk"] = vkey
        return "(" + " OR ".join(conds) + ")", p

    cond, p = acc_where()
    acc = (await db.execute(text(f"SELECT at, kind, method, route, status, ip, user_agent, detail FROM access_events WHERE at >= :a AND at < :b AND {cond} ORDER BY at DESC LIMIT 500"), p)).all()
    wconds, wp = [], {"a": a, "b": b}
    if uid: wconds.append("user_id = :uid"); wp["uid"] = uid
    if sessions: wconds.append("session_id = ANY(:ss)"); wp["ss"] = list(sessions)
    web = (await db.execute(text(f"SELECT created_at, event_type, path, label FROM analytics_events WHERE created_at >= :a AND created_at < :b AND ({' OR '.join(wconds)}) ORDER BY created_at DESC LIMIT 800"), wp)).all() if wconds else []

    ev: list[dict] = []
    ips: set[str] = set(); devices: set[str] = set()
    logins_ok = logins_bad = 0
    for at, kind, method, route, status, ip, ua, detail in acc:
        if ip: ips.add(ip)
        if ua: devices.add(ua[:80])
        if kind == "login":
            if 200 <= status < 300:
                logins_ok += 1; ev.append(_event(at, "login", "Signed in", f"{ip or ''}", "good"))
            else:
                logins_bad += 1; why = {401: "wrong password", 403: "account suspended", 423: "account locked", 429: "too many attempts"}.get(status, f"HTTP {status}")
                ev.append(_event(at, "login", f"Sign-in failed ({why})", f"aimed at {detail or 'an unrecognised number'} · {ip or ''}", "bad"))
        elif kind == "action":
            ev.append(_event(at, "action", f"{method} {route.replace('/api/v1', '')}", f"HTTP {status}", "bad" if status >= 400 else "info"))
        elif kind == "visit":
            ev.append(_event(at, "visit", "Opened the app", f"{ip or ''}", "info"))
    pageviews = clicks = 0
    paths: dict[str, int] = {}
    for at, et, path, label in web:
        if et == "pageview":
            pageviews += 1; paths[path] = paths.get(path, 0) + 1
            ev.append(_event(at, "page", f"Viewed {SERVICE_PAGES.get(path, path)}", None, "info"))
        else:
            clicks += 1; ev.append(_event(at, "click", f"Tapped “{label or 'something'}”", path, "info"))

    purchases: list[dict] = []
    stats = {"purchases_ok": 0, "purchases_failed": 0, "purchases_pending": 0, "spent_kobo": 0, "funded_kobo": 0, "withdrawn_kobo": 0}
    insights: list[dict] = []
    if uid:
        from app.models.bill_payment import Biller, BillPaymentRequest
        from app.models.wallet import TxCategory, TxType, Wallet, WalletTransaction
        from app.models.withdrawal import Withdrawal
        bills = (await db.execute(select(BillPaymentRequest, Biller.name, Biller.product_name).join(Biller, Biller.id == BillPaymentRequest.biller_id, isouter=True)
                                  .where(BillPaymentRequest.customer_id == uid, BillPaymentRequest.created_at >= a, BillPaymentRequest.created_at < b)
                                  .order_by(BillPaymentRequest.created_at.desc()).limit(200))).all()
        for r, bname, pname in bills:
            s = r.status.value if hasattr(r.status, "value") else str(r.status)
            label = f"{bname or 'Bill'} {pname or ''}".strip()
            tone = "good" if s == "completed" else "bad" if s in ("failed", "reversed") else "warn"
            stats["purchases_ok" if s == "completed" else "purchases_failed" if s in ("failed", "reversed") else "purchases_pending"] += 1
            if s == "completed":
                stats["spent_kobo"] += int(r.amount_kobo or 0)
            ev.append(_event(r.created_at, "purchase", f"{label}: {s.upper()}", (r.failure_reason or None), tone, int(r.amount_kobo or 0)))
            purchases.append({"status": s, "at": r.created_at, "label": label, "reason": r.failure_reason})
        txs = (await db.execute(select(WalletTransaction).join(Wallet, Wallet.id == WalletTransaction.wallet_id)
                                .where(Wallet.owner_id == uid, WalletTransaction.created_at >= a, WalletTransaction.created_at < b)
                                .order_by(WalletTransaction.created_at.desc()).limit(200))).scalars().all()
        for t in txs:
            if t.category == TxCategory.WALLET_FUNDING and t.type == TxType.CREDIT:
                stats["funded_kobo"] += int(t.amount_kobo); ev.append(_event(t.created_at, "funding", "Wallet funded", t.description, "good", int(t.amount_kobo)))
            elif t.category in (TxCategory.CONTRIBUTION, TxCategory.OFFICER_CONTRIBUTION):
                ev.append(_event(t.created_at, "contribution", "Contribution", t.description, "info", int(t.amount_kobo)))
        wds = (await db.execute(select(Withdrawal).where(Withdrawal.customer_id == uid, Withdrawal.requested_at >= a, Withdrawal.requested_at < b).order_by(Withdrawal.requested_at.desc()).limit(50))).scalars().all()
        for w in wds:
            st = w.status.value if hasattr(w.status, "value") else str(w.status)
            stats["withdrawn_kobo"] += int(w.requested_amount_kobo) if st == "paid" else 0
            ev.append(_event(w.requested_at, "withdrawal", f"Withdrawal: {st.upper()}", None, "good" if st == "paid" else "warn", int(w.requested_amount_kobo)))

        # insights: what this person's visit actually amounted to
        buying_views = sum(n for p, n in paths.items() if p in BUYING_PAGES)
        if buying_views and not purchases:
            insights.append({"tone": "warn", "title": "Looked, but bought nothing", "text": f"Opened a buying page {buying_views} time(s) and made no purchase in this period. Worth a follow-up."})
        failed = [x for x in purchases if x["status"] in ("failed", "reversed")]
        if failed:
            f = failed[0]
            insights.append({"tone": "bad", "title": f"{len(failed)} purchase(s) failed", "text": f"Most recent: {f['label']}" + (f" ({f['reason']})" if f["reason"] else "") + ". This customer may be thinking of leaving."})
        pend = [x for x in purchases if x["status"] in ("pending", "pending_validation", "validated") and (datetime.now(timezone.utc) - x["at"]).total_seconds() > 600]
        if pend:
            insights.append({"tone": "warn", "title": f"{len(pend)} purchase(s) still pending", "text": "Pending for more than 10 minutes. Check Bills Center."})
        if stats["funded_kobo"] and not purchases and not buying_views:
            insights.append({"tone": "info", "title": "Funded the wallet but has not spent", "text": "Money came in and nothing was bought yet."})
    if logins_bad >= 3:
        insights.append({"tone": "bad", "title": f"{logins_bad} failed sign-ins", "text": "Could be a forgotten password, or someone guessing. Check the IP addresses below."})
    if len(ips) >= 4:
        insights.append({"tone": "warn", "title": f"Used {len(ips)} different networks", "text": "Several IP addresses in this period."})
    if acc and not pageviews and not clicks:
        insights.append({"tone": "warn", "title": "Server activity with no app screens", "text": "Requests reached the server but the browser tracker saw nothing. Could be a script, a bot or an ad-blocker."})

    ev.sort(key=lambda e: e["at"] or "", reverse=True)
    first = min((e["at"] for e in ev if e["at"]), default=None)
    last = max((e["at"] for e in ev if e["at"]), default=None)
    return {
        "key": key, "range": rng,
        "person": {"name": user.full_name if user else "Signed-out visitor", "phone": user.phone_number if user else None, "role": user.role.value if user else "visitor",
                   "status": user.status.value if user and hasattr(user.status, "value") else None, "customer_id": str(user.id) if user and user.role.value == "customer" else None},
        "stats": {"pageviews": pageviews, "clicks": clicks, "logins_ok": logins_ok, "logins_failed": logins_bad, **stats, "first": first, "last": last, "networks": sorted(ips)[:8], "devices": sorted(devices)[:5]},
        "insights": insights, "timeline": ev[:400],
    }

"""Runs the REAL bill_payment_service against an in-memory SQLite database and scripted fake suppliers (Monnify, GYKDATASUB).
Everything that is patched is restored by pytest's monkeypatch after each test."""
import os
import uuid
from datetime import datetime, timedelta, timezone

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite://")
import pytest

pytest.importorskip("aiosqlite")

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers every table)
import app.services.alert_service as alerts
from app.core.database import Base
from app.integrations.monnify_bills import MonnifyBillsError
from app.models.bill_payment import Biller, BillerCategory, BillPaymentRequest, BillPaymentStatus
from app.models.identity_service import InitiatedBy
from app.models.wallet import Wallet, WalletTransaction
from app.services import bill_config, bill_payment_service as S, provider_router

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles


@compiles(JSONB, "sqlite")
def _jsonb_as_json(type_, compiler, **kw):      # the tests run on SQLite, which has plain JSON
    return "JSON"


from app.models.audit import AuditLog
from app.models.bill_center import MonnifyWalletEvent, SupplierBalanceLog, SupplierIncident
from app.models.user import User

TABLES = [User.__table__, AuditLog.__table__, Wallet.__table__, WalletTransaction.__table__, Biller.__table__, BillPaymentRequest.__table__,
          SupplierIncident.__table__, SupplierBalanceLog.__table__, MonnifyWalletEvent.__table__]
DATETIME_COLUMNS = ("created_at", "completed_at", "vend_sent_at", "last_checked_at", "needs_review_at", "opened_at", "closed_at", "resolved_at", "completeness_checked_at", "at")


class FakeMonnify:
    def __init__(self, vend=None, requery=None):
        self.vend, self.rq, self.vend_calls, self.rq_calls = list(vend or []), list(requery or []), [], []

    async def vend_bill(self, **kw):
        self.vend_calls.append(kw)
        x = self.vend.pop(0) if self.vend else {"vendStatus": "SUCCESS", "transactionReference": "MFBP1"}
        if isinstance(x, Exception):
            raise x
        return x

    async def requery_bill(self, reference):
        self.rq_calls.append(reference)
        x = self.rq.pop(0) if self.rq else MonnifyBillsError("not found", retriable=False)
        if isinstance(x, Exception):
            raise x
        return x

    async def validate_customer(self, **kw):
        raise MonnifyBillsError("Biller not found")


class FakeGyk:
    configured = True

    def __init__(self, buy=None, history=None):
        self.buy, self.history, self.buy_calls, self.find_calls = list(buy or []), history, [], []

    async def buy_airtime(self, **kw):
        self.buy_calls.append(kw)
        x = self.buy.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    buy_data = buy_airtime

    async def find_purchase(self, **kw):
        self.find_calls.append(kw)
        return self.history(kw) if callable(self.history) else self.history


class Env:
    def __init__(self, monkeypatch):
        self.mp, self.alerts, self.notifications = monkeypatch, [], []
        self.down: set = set()

    async def start(self):
        mp = self.mp
        self.engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        async with self.engine.begin() as c:
            await c.run_sync(lambda sc: Base.metadata.create_all(sc, tables=TABLES))
        self.Session = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

        def utc(target, *a):   # SQLite hands datetimes back naive; the service compares them with aware ones
            for k in DATETIME_COLUMNS:
                v = getattr(target, k, None)
                if v is not None and v.tzinfo is None:
                    target.__dict__[k] = v.replace(tzinfo=timezone.utc)
        for M in (BillPaymentRequest, Wallet, WalletTransaction, Biller, SupplierIncident, SupplierBalanceLog):
            event.listen(M, "load", utc)
            event.listen(M, "refresh", utc)

        async def is_down(n): return n in self.down
        async def nothing(*a, **k): return None
        async def note_fail(n): return False
        mp.setattr(provider_router, "is_down", is_down)
        mp.setattr(provider_router, "note_failure", note_fail)
        mp.setattr(provider_router, "note_success", nothing)
        mp.setattr(provider_router, "vtu_ready", lambda: True)

        # supplier health: same database, an in-memory counter instead of Redis, and "paused" == the env.down set
        from app.services import supplier_health as SH
        self.counters = {}
        class FakeRedis:
            async def incr(_, k): self.counters[k] = self.counters.get(k, 0) + 1; return self.counters[k]
            async def expire(_, *a): return True
        async def redis(): return FakeRedis()
        async def mark_down(n, seconds, *, incident=False): self.down.add(n)
        async def clear_down(n): self.down.discard(n); self.counters.clear()
        mp.setattr(provider_router, "_redis", redis)
        mp.setattr(provider_router, "mark_down", mark_down)
        mp.setattr(provider_router, "clear_down", clear_down)
        mp.setattr(SH, "_session", lambda: self.Session())
        mp.setattr(S, "log_action", nothing)
        mp.setattr(S.asyncio, "sleep", nothing)

        async def cfg(db):
            c = dict(bill_config.DEFAULTS)
            c["networks"] = dict(c["networks"])
            return c
        mp.setattr(S.bill_config, "get_bills_config", cfg)
        mp.setattr(alerts, "raise_alert_soon", lambda **k: self.alerts.append(k))

        async def raise_alert(**k): self.alerts.append(k)
        mp.setattr(alerts, "raise_alert", raise_alert)

        async def notify(*a, **k): self.notifications.append(k or a)
        mp.setattr(S, "_notify_customer", notify)
        return self

    def use(self, monnify=None, gyk=None):
        if monnify is not None:
            self.mp.setattr(S, "get_bills_provider", lambda: monnify)
        if gyk is not None:
            self.mp.setattr(S, "get_vtu_provider", lambda: gyk)
            self.mp.setattr(provider_router, "get_vtu_provider", lambda: gyk)

    async def seed(self, balance=100_000_00, category=BillerCategory.AIRTIME, name="MTN", product="MTN Top up", price=None, provider="monnify"):
        async with self.Session() as db:
            cust = uuid.uuid4()
            db.add(Wallet(owner_id=cust, balance_kobo=balance))
            b = Biller(monnify_biller_id=f"B{uuid.uuid4().hex[:6]}", category=category, name=name, product_id="P1", product_name=product,
                       price_kobo=price, provider=provider, markup_percent=0, commission_percent=0)
            db.add(b)
            await db.commit()
            return cust, b.id

    async def balance(self, cust):
        async with self.Session() as db:
            return (await db.execute(select(Wallet.balance_kobo).where(Wallet.owner_id == cust))).scalar_one()

    async def pay(self, cust, biller_id, phone="08031234567", amount=100_00, **kw):
        async with self.Session() as db:
            return await S.pay_bill(db, customer_id=cust, biller_id=biller_id, customer_reference=phone, amount_kobo=amount,
                                    initiated_by=InitiatedBy.CUSTOMER, **kw)

    async def resolve(self, rid):
        async with self.Session() as db:
            return await S.resolve_pending_bill(db, rid)

    async def sweep(self):
        async with self.Session() as db:
            return await S.sweep_pending_bills(db)

    async def row(self, rid):
        async with self.Session() as db:
            return await db.get(BillPaymentRequest, rid)

    async def age(self, rid, minutes, **cols):
        async with self.Session() as db:
            r = await db.get(BillPaymentRequest, rid)
            r.created_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
            for k, v in cols.items():
                setattr(r, k, v)
            await db.commit()

    async def credits(self, cust):
        async with self.Session() as db:
            w = (await db.execute(select(Wallet).where(Wallet.owner_id == cust))).scalar_one()
            return (await db.execute(select(WalletTransaction).where(WalletTransaction.wallet_id == w.id, WalletTransaction.type == "credit"))).scalars().all()

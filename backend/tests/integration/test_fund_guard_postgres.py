"""The fund guard on a REAL Postgres. Needs TEST_DATABASE_URL (a throwaway database; the public schema is DROPPED and rebuilt) and DATABASE_URL pointing at the same one.
The point of this file: real money must never be flagged, and the attack shapes must be."""
import os
import uuid

import pytest

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL or os.environ.get("DATABASE_URL") != URL, reason="needs TEST_DATABASE_URL == DATABASE_URL (a throwaway Postgres)")


async def _setup():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    import app.main  # noqa: F401
    from app.core.database import Base
    eng = create_async_engine(URL)
    async with eng.begin() as c:
        await c.execute(text("drop schema public cascade")); await c.execute(text("create schema public"))
        for seq in ("customer_number_seq", "coop_card_seq", "card_number_seq"):
            await c.execute(text(f"create sequence {seq}"))
        await c.run_sync(Base.metadata.create_all)
        # also apply the real migration file (the new table has no model), which tests the SQL itself, twice, as a migration must be re-runnable
        import importlib.util, pathlib
        spec = importlib.util.spec_from_file_location("run083", pathlib.Path(__file__).resolve().parents[2] / "run_migration_083.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        sql = (pathlib.Path(__file__).resolve().parents[3] / "supabase" / "migrations" / "083_wallet_freeze_reason.sql").read_text()
        for _ in range(2):
            for stmt in mod.statements(sql):
                await c.execute(text(stmt))
    return async_sessionmaker(eng, expire_on_commit=False)


async def _customer(db, n):
    from app.models.user import User, UserRole
    from app.services.wallet_service import get_or_create_wallet
    u = User(id=uuid.uuid4(), full_name=f"Customer {n}", phone_number=f"0801000{n:04d}", role=UserRole.CUSTOMER)
    db.add(u); await db.flush()
    return u, await get_or_create_wallet(db, u.id)


@pytest.mark.asyncio
async def test_real_funding_is_never_flagged_and_unproven_funding_is():
    from sqlalchemy import select, text
    from app.models.system_alert import SystemAlert
    from app.models.wallet import TxCategory, Wallet
    from app.services import fund_guard
    from app.services.fund_guard import funding_authority
    from app.services.settings_service import set_config_value
    from app.services.wallet_service import credit_wallet

    S = await _setup()
    async with S() as db:
        a, wa = await _customer(db, 1); b, wb = await _customer(db, 2); c, wc = await _customer(db, 3); d, wd = await _customer(db, 4)
        await db.commit()
        # 1. every legitimate path declares itself: nothing is flagged, in the strictest mode
        director = a.id
        await set_config_value(db, key=fund_guard.MODE_KEY, value="freeze", updated_by=director); await db.commit()
        with funding_authority("monnify"):
            await credit_wallet(db, wallet=wa, amount_kobo=500_000, category=TxCategory.WALLET_FUNDING, reference="MNFY|REAL|1", description="Monnify deposit", initiated_by=a.id, related_entity_type="wallet_funding")
        await db.commit()
        assert (await db.get(Wallet, wa.id, populate_existing=True)).is_frozen is False
        assert (await db.execute(select(SystemAlert))).scalars().first() is None

        # 2. a funding credit that declared no source is flagged and, in freeze mode, the wallet is frozen with the reason
        await credit_wallet(db, wallet=wb, amount_kobo=900_000, category=TxCategory.WALLET_FUNDING, reference="SCRIPT-1", description="x", initiated_by=b.id)
        await db.commit()
        wb2 = await db.get(Wallet, wb.id, populate_existing=True)
        assert wb2.is_frozen and wb2.frozen_reason == fund_guard.FROZEN_REASON and wb2.frozen_by_system
        assert (await db.execute(select(SystemAlert).where(SystemAlert.dedupe_key == f"fund-guard:{wb.id}"))).scalars().first() is not None

        # 3. in alert-only mode the same thing raises an alert and changes nothing
        await set_config_value(db, key=fund_guard.MODE_KEY, value="alert", updated_by=director); await db.commit()
        await credit_wallet(db, wallet=wc, amount_kobo=100_000, category=TxCategory.WALLET_FUNDING, reference="SCRIPT-2", description="x", initiated_by=c.id)
        await db.commit()
        assert (await db.get(Wallet, wc.id, populate_existing=True)).is_frozen is False
        assert (await db.execute(select(SystemAlert).where(SystemAlert.dedupe_key == f"fund-guard:{wc.id}"))).scalars().first() is not None

    # 4. the watcher: proven rows are left alone, rows written behind the app's back are caught
    async with S() as db:
        from app.models.funding_fee import FundingRecord  # noqa: F401
        await set_config_value(db, key=fund_guard.MODE_KEY, value="freeze", updated_by=a.id); await db.commit()
        await fund_guard.scan(db)                                   # first look: records what every wallet looks like now
        assert (await db.get(Wallet, wd.id, populate_existing=True)).is_frozen is False
        # a LEGITIMATE credit through the app moves balance and ledger together: not flagged
        from app.models.funding_fee import FundingRecord
        with funding_authority("monnify"):
            await credit_wallet(db, wallet=wd, amount_kobo=250_000, category=TxCategory.WALLET_FUNDING, reference="MNFY|REAL|2", description="d", initiated_by=d.id, related_entity_type="wallet_funding")
        db.add(FundingRecord(reference="MNFY|REAL|2", wallet_id=wd.id, user_id=d.id, gross_kobo=250_000, customer_fee_kobo=0, credited_kobo=250_000, monnify_fee_kobo=None))   # the webhook writes this in the same transaction
        await db.commit()
        res = await fund_guard.scan(db)
        assert res["tampered"] == 0 and (await db.get(Wallet, wd.id, populate_existing=True)).is_frozen is False
        # someone edits the balance directly: the ledger did not move, the balance did
        await db.execute(text("update wallets set balance_kobo = balance_kobo + 7777700 where id = :w"), {"w": wd.id})
        await db.commit()
        res = await fund_guard.scan(db)
        assert res["tampered"] == 1
        assert (await db.get(Wallet, wd.id, populate_existing=True)).is_frozen is True
        # a director's manual funding (with the audit line the real endpoint writes) and a cooperative move are proven: never flagged
        from app.utils.audit import log_action
        e, we = await _customer(db, 5); f, wf = await _customer(db, 6)
        await db.commit()
        with funding_authority("director"):
            await credit_wallet(db, wallet=we, amount_kobo=300_000, category=TxCategory.WALLET_FUNDING, reference="MANUAL-ABC123", description="m", initiated_by=a.id)
        await log_action(db, actor_id=a.id, action="wallet.manual_funding", entity_type="user", entity_id=str(e.id), new_value={"amount_kobo": 300_000, "reference": "MANUAL-ABC123"})
        with funding_authority("system"):
            await credit_wallet(db, wallet=wf, amount_kobo=120_000, category=TxCategory.WALLET_FUNDING, reference="coop:payout-1", description="c", initiated_by=f.id, related_entity_type="coop")
        await db.commit()
        res = await fund_guard.scan(db)
        assert res == {"unproven": 0, "tampered": 0}
        assert (await db.get(Wallet, we.id, populate_existing=True)).is_frozen is False and (await db.get(Wallet, wf.id, populate_existing=True)).is_frozen is False
        # a fake "manual" reference with NO audit line behind it is caught
        g, wg = await _customer(db, 7)
        await db.commit()
        await db.execute(text("insert into wallet_transactions (id, wallet_id, type, category, amount_kobo, balance_after_kobo, reference, description, initiated_by, created_at) "
                              "values (gen_random_uuid(), :w, 'credit', 'wallet_funding', 500000, 500000, 'MANUAL-FAKE999', 'x', :u, now())"), {"w": wg.id, "u": g.id})
        await db.commit()
        res = await fund_guard.scan(db)
        assert res["unproven"] == 1 and (await db.get(Wallet, wg.id, populate_existing=True)).is_frozen is True

"""Shared set-up for the MonieKing Groups integration tests: a real Postgres, the real migration 078, and a cast of people."""
import os
from datetime import date
from pathlib import Path

TEST_DB_URL = os.environ.get("TEST_DATABASE_URL", "")
_db_name = TEST_DB_URL.rsplit("/", 1)[-1].split("?")[0].lower() if TEST_DB_URL else ""
ENABLED = bool(TEST_DB_URL) and "test" in _db_name
if ENABLED:
    os.environ["DATABASE_URL"] = TEST_DB_URL

NAIRA = 100


def statements(sql: str):
    out, buf, in_d = [], [], False
    for line in sql.splitlines():
        s = line.strip()
        if not buf and (not s or s.startswith("--")):
            continue
        buf.append(line)
        if line.count("$$") % 2 == 1:
            in_d = not in_d
        if not in_d and s.endswith(";"):
            out.append("\n".join(buf))
            buf = []
    return out


class World:
    pass


async def build() -> "World":
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    import app.main  # noqa: F401  (registers every model)
    from app.core.database import Base
    from app.core.security import hash_withdrawal_password
    from app.models.user import User, UserRole
    from app.groups import settings_store

    w = World()
    w.engine = create_async_engine(TEST_DB_URL)
    sql = (Path(__file__).resolve().parents[3] / "supabase" / "migrations" / "078_monieking_groups.sql").read_text()
    async with w.engine.begin() as conn:
        for stmt in ("DROP SCHEMA public CASCADE", "CREATE SCHEMA public", "CREATE EXTENSION IF NOT EXISTS pgcrypto",
                     "CREATE SEQUENCE card_number_seq START 1015", "CREATE SEQUENCE customer_number_seq START 1000"):
            await conn.execute(text(stmt))
        tables = [t for t in Base.metadata.sorted_tables if not t.name.startswith("mg_")]
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
        for st in statements(sql):                       # the REAL migration builds every Groups table, trigger and index
            await conn.execute(text(st))
    w.maker = async_sessionmaker(w.engine, class_=AsyncSession, expire_on_commit=False)
    w.db = w.maker()
    w.users = {}
    cast = [("ada", UserRole.CUSTOMER, "Ada Obi"), ("bola", UserRole.CUSTOMER, "Bola Ade"), ("chike", UserRole.CUSTOMER, "Chike Eze"),
            ("dayo", UserRole.CUSTOMER, "Dayo Bello"), ("eze", UserRole.CUSTOMER, "Eze Nwa"), ("noid", UserRole.CUSTOMER, "No Verification"),
            ("dir1", UserRole.DIRECTOR, "Director One"), ("dir2", UserRole.DIRECTOR, "Director Two"), ("dir3", UserRole.DIRECTOR, "Director Three"),
            ("fin1", UserRole.ADMIN, "Finance Officer"), ("fin2", UserRole.ADMIN, "Finance Supervisor"), ("risk", UserRole.DIRECTOR, "Risk Officer"),
            ("staffer", UserRole.OFFICER, "Field Officer")]
    for i, (key, role, name) in enumerate(cast):
        u = User(role=role, full_name=name, phone_number=f"0801000{i:04d}", nin_linked=(key != "noid"), payment_pin_hash=hash_withdrawal_password("7391"))
        w.db.add(u)
        await w.db.flush()
        w.users[key] = u
    from app.groups import staff
    for key, role in (("fin1", "finance_officer"), ("fin2", "finance_supervisor"), ("risk", "risk_officer"), ("fin2", "accountant")):
        await staff.grant(w.db, w.users["dir1"], w.users[key].id, role)
    await settings_store.set_setting(w.db, "pilot_only", "false", w.users["dir1"].id, "tests")
    await settings_store.set_setting(w.db, "step_up_required", "false", w.users["dir1"].id, "tests")
    await w.db.commit()
    return w


async def rules(w):
    from app.groups.settings_store import load_rules
    return await load_rules(w.db)


async def setting(w, key, value):
    from app.groups import settings_store
    await settings_store.set_setting(w.db, key, value, w.users["dir1"].id, "test change")
    await w.db.flush()


def resolver(name):
    async def r(acct, bank):
        return name
    return r


async def make_live_group(w, *, officers=("bola", "chike"), members=("dayo", "eze"), amount=500_000, cycles=4, freq="monthly", target=None, partial=False, overpay=True, grace=0, exit_charge_bps=0):
    """A fully active group of ada (admin), two officers and two members, with every member's terms accepted."""
    from app.groups import service
    r = await rules(w)
    g = await service.create_group(w.db, r, w.users["ada"], {"name": "Obi Family Fund", "purpose": "Family project", "exit_policy_text": "Leavers get back their proportional share.", "category": "family",
                                                           "exit_charge_bps": exit_charge_bps})
    adm = await service.get_member(w.db, g.id, w.users["ada"].id)
    n_members = 1 + len(officers) + len(members)
    await service.save_plan(w.db, r, adm, g, {"amount_kobo": amount, "frequency": freq, "start_date": date.today().isoformat(), "cycles_count": cycles,
                                               "target_kobo": target or amount * n_members * cycles, "allow_partial": partial, "allow_overpay": overpay, "grace_days": grace})
    inv = await service.create_invite(w.db, r, adm, g, as_link=True, max_uses=20)
    terms = await service.terms_for(w.db, r, g)
    for key in officers + members:
        await service.accept_invite(w.db, r, w.users[key], inv["token"], terms["digest"])
    await service.accept_terms(w.db, r, w.users["ada"], g, terms["digest"])
    for key in officers:
        await service.set_role(w.db, adm, g, w.users[key].id, "officer")
    await service.activate_group(w.db, r, adm, g, True)
    await w.db.flush()
    return g

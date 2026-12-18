"""
Migration 080: officer-managed cooperative (supabase/migrations/080_officer_coop.sql).
Adds columns only (users.registered_name, self_login_count, officer_edit_locked_at; coop_members.joined_by_officer_id,
coop_sms_enabled, sms_accrued_kobo). Additive and idempotent. RUN THIS BEFORE deploying the code that uses them.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import asyncio
from pathlib import Path
from sqlalchemy import text
from app.core.database import engine

SQL_FILE = Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "080_officer_coop.sql"


def statements(sql: str) -> list[str]:
    out, buf, in_dollar = [], [], False
    for line in sql.splitlines():
        s = line.strip()
        if not buf and (not s or s.startswith("--")):
            continue
        buf.append(line)
        if line.count("$$") % 2 == 1:
            in_dollar = not in_dollar
        if not in_dollar and s.endswith(";"):
            out.append("\n".join(buf))
            buf = []
    return out


async def run():
    stmts = statements(SQL_FILE.read_text())
    async with engine.begin() as conn:
        for i, stmt in enumerate(stmts, 1):
            print(f"[migration 080] running statement {i}/{len(stmts)}...")
            await conn.execute(text(stmt))
    print("[migration 080] done.")


if __name__ == "__main__":
    asyncio.run(run())

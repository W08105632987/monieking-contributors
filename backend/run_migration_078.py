"""
Migration 078: MonieKing Groups (supabase/migrations/078_monieking_groups.sql).
New tables only (all prefixed mg_) plus three new wallet transaction categories. Additive and idempotent.
RUN THIS BEFORE deploying the code that uses MonieKing Groups.
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import asyncio
from pathlib import Path
from sqlalchemy import text
from app.core.database import engine

SQL_FILE = Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "078_monieking_groups.sql"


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
            print(f"[migration 078] running statement {i}/{len(stmts)}...")
            await conn.execute(text(stmt))
    print("[migration 078] done.")


if __name__ == "__main__":
    asyncio.run(run())

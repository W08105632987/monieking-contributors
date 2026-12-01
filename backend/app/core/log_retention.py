"""Rules for pruning the three LOG tables that only ever grow: health_check_results, analytics_events and supplier_balance_log.

Deliberately tiny and dependency-free so it can be unit-tested without a database.

Safety, by design:
  * Only the three tables named in TARGETS can ever be touched. Nothing here knows about users, wallets, cards,
    withdrawals, notifications, bills or verification data.
  * The age is clamped to a floor, so a typo in an environment variable (0, -1, "") can never wipe a whole table.
  * Rows are removed in small batches and the number of batches per run is capped.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

BATCH_SIZE = 5000
MAX_BATCHES_PER_TABLE = 40        # at most 200,000 rows per table per run; the next nightly run continues


@dataclass(frozen=True)
class Target:
    table: str
    time_column: str
    default_days: int
    min_days: int


TARGETS = (
    Target("health_check_results", "checked_at", default_days=7, min_days=3),
    Target("analytics_events", "created_at", default_days=60, min_days=14),
    Target("supplier_balance_log", "at", default_days=30, min_days=7),   # one row per supplier per minute; only a short trend is ever shown
)


def clamp_days(value, default: int, minimum: int) -> int:
    """A usable retention age in days: the default when the value is missing or not a number, never below the floor."""
    try:
        days = int(value)
    except (TypeError, ValueError):
        days = default
    return max(minimum, days)


def cutoff_for(now: datetime, days: int) -> datetime:
    return now - timedelta(days=days)


def count_sql(t: Target) -> str:
    return f"SELECT count(*) FROM {t.table} WHERE {t.time_column} < :cutoff"


def delete_batch_sql(t: Target) -> str:
    # Postgres has no DELETE ... LIMIT, so pick one batch of primary keys first.
    return (f"DELETE FROM {t.table} WHERE id IN "
            f"(SELECT id FROM {t.table} WHERE {t.time_column} < :cutoff ORDER BY {t.time_column} LIMIT :batch)")

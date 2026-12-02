"""The nightly log prune can only ever touch three log tables, and a bad setting can never wipe them.
Pure logic: no database needed."""
from datetime import datetime, timedelta, timezone

from app.core import log_retention as R


def test_only_the_three_log_tables_are_targets():
    assert {t.table for t in R.TARGETS} == {"health_check_results", "analytics_events", "supplier_balance_log"}


def test_generated_sql_names_only_those_tables():
    forbidden = ("users", "wallet", "withdrawal", "contribution", "notification", "bill_payment", "verification",
                 "audit_logs", "director_activity")
    for t in R.TARGETS:
        for sql in (R.count_sql(t), R.delete_batch_sql(t)):
            assert t.table in sql
            assert not any(word in sql for word in forbidden)
            assert ":cutoff" in sql           # always bounded by an age, never a bare DELETE


def test_delete_is_batched():
    for t in R.TARGETS:
        assert "LIMIT :batch" in R.delete_batch_sql(t)
    assert 0 < R.BATCH_SIZE <= 10000
    assert 0 < R.MAX_BATCHES_PER_TABLE <= 100


def test_bad_settings_can_never_wipe_a_table():
    for t in R.TARGETS:
        for bad in (0, -5, 1, "0", None, "", "abc", 2.9):
            assert R.clamp_days(bad, t.default_days, t.min_days) >= t.min_days
    # a missing / unreadable value falls back to the default
    assert R.clamp_days(None, 7, 3) == 7
    assert R.clamp_days("abc", 60, 14) == 60


def test_normal_values_are_respected():
    assert R.clamp_days(7, 7, 3) == 7
    assert R.clamp_days("90", 60, 14) == 90
    assert R.clamp_days(3, 7, 3) == 3          # exactly the floor is allowed


def test_cutoff_is_in_the_past():
    now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
    assert R.cutoff_for(now, 7) == now - timedelta(days=7)
    assert R.cutoff_for(now, 7) < now

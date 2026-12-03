from types import SimpleNamespace as NS
from datetime import datetime, timezone

from app.history.feed import coop_withdrawal_item, group_payment_item, withdrawal_item

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_group_payment_is_a_completed_contribution():
    r = group_payment_item(NS(id=1, status="completed", wallet_debit_kobo=300000, created_at=NOW, is_test=True), "Ade Group")
    assert r["source"] == "group" and r["status"] == "completed" and r["amount_kobo"] == 300000 and "Ade Group" in r["title"]


def test_withdrawal_statuses_map_to_filter_buckets():
    mk = lambda st: withdrawal_item(NS(id=1, status=st, requested_amount_kobo=5, requested_at=NOW, rejection_reason="no", bank_name="B", account_name="A"))
    assert mk("paid")["status"] == "completed"
    assert mk("rejected")["status"] == "failed"
    assert mk("claimed")["status"] == "pending" and mk("pending")["status"] == "pending"


def test_coop_withdrawal_maps():
    r = coop_withdrawal_item(NS(id=2, status="rejected", amount_kobo=9, created_at=NOW, reason="x"))
    assert r["source"] == "coop" and r["status"] == "failed"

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


def test_worker_kyc_gate_rules():
    from app.services.kyc_gate import require_buyer_kyc, worker_blocked_until_kyc
    import pytest
    from fastapi import HTTPException
    mk = lambda role, nin, created: NS(role=role, nin_linked=nin, bvn_linked=False, created_at=created)
    with pytest.raises(HTTPException):
        require_buyer_kyc(mk("service_worker", False, NOW))
    require_buyer_kyc(mk("service_worker", True, NOW))
    require_buyer_kyc(mk("director", False, NOW))
    old = datetime(2026, 1, 1, tzinfo=timezone.utc); new = datetime(2026, 12, 6, tzinfo=timezone.utc)
    assert not worker_blocked_until_kyc(mk("service_worker", False, old))      # existing workers keep working
    assert worker_blocked_until_kyc(mk("service_worker", False, new))          # new workers must verify first
    assert not worker_blocked_until_kyc(mk("service_worker", True, new))
    assert not worker_blocked_until_kyc(mk("customer", False, new))

"""Accounting for worker-handled services: WHO did the job decides what it cost us.

A company worker's job costs us the provider's charge. An affiliated worker pays the provider out of their own pocket, so the job costs
us only the commission we pay the worker. Charging both for an affiliated job understated our profit.
"""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from tests.integration import groups_world as GW

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")

PRICE, PROVIDER, COMMISSION = 1_000_000, 500_000, 300_000           # N10,000 charged · N5,000 the provider charges · N3,000 commission


def run(coro):
    return asyncio.run(coro)


def test_affiliated_jobs_do_not_carry_the_provider_cost():
    async def go():
        from app.models.accounting import CostRate
        from app.models.manual_service_request import CommissionStatus, ManualServiceRequest, ManualServiceStatus
        from app.services import accounting_service as acc
        w = await GW.build()
        cust = w.users["ada"]
        now = datetime.now(timezone.utc)

        def job(kind, commission):
            return ManualServiceRequest(user_id=cust.id, service_category="nin_modification", service_type="", price_kobo=PRICE, consent_given=True,
                                        status=ManualServiceStatus.SUCCESSFUL, worker_status="successful", worker_type=kind, worker_commission_kobo=commission,
                                        commission_status=CommissionStatus.CLEARED, completed_at=now)
        w.db.add_all([job("company", 0), job("affiliated", COMMISSION), job("affiliated", COMMISSION)])
        await w.db.flush()
        start, end = now - timedelta(days=1), now + timedelta(days=1)

        # The provider's price has not been typed yet: only the COMPANY job is flagged as unpriced (affiliated jobs need no provider price).
        row = [r for r in await acc.service_rows(w.db, start, end) if r["key"] == "manual_nin_modification"][0]
        assert row["unpriced_events"] == 1 and row["company_jobs"] == 1 and row["affiliated_jobs"] == 2

        w.db.add(CostRate(rate_key="identity.nin_modification", mode="flat", value=PROVIDER / 100, effective_from=now - timedelta(days=30)))
        await w.db.flush()
        row = [r for r in await acc.service_rows(w.db, start, end) if r["key"] == "manual_nin_modification"][0]
        assert row["revenue_kobo"] == 3 * PRICE
        assert row["provider_cost_kobo"] == PROVIDER                              # paid once, for the company job only
        assert row["commission_kobo"] == 2 * COMMISSION                           # the two affiliated jobs
        assert row["cost_kobo"] == PROVIDER + 2 * COMMISSION
        assert row["margin_kobo"] == (PRICE - PROVIDER) + 2 * (PRICE - COMMISSION)
        assert row["unpriced_events"] == 0
        tier = row["tiers"][0]
        assert (tier["company_jobs"], tier["affiliated_jobs"], tier["provider_cost_kobo"]) == (1, 2, PROVIDER)
        assert tier["margin_kobo"] == row["margin_kobo"]
        await w.db.rollback()
    run(go())

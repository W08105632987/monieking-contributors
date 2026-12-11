"""Saving the company year, and what happens to changes that were already scheduled for next year."""
import asyncio
from datetime import date, datetime, timezone

import pytest

from tests.integration import groups_world as GW

pytestmark = pytest.mark.skipif(not GW.ENABLED, reason="set TEST_DATABASE_URL to a throwaway database whose name contains 'test'")


def run(coro):
    return asyncio.run(coro)


def test_save_load_and_move_scheduled_changes():
    async def go():
        from app.models.settings import PendingRateChange, PendingRateChangeStatus
        from app.services import company_year as CY
        from app.services.settings_service import set_config_value
        w = await GW.build()
        d = w.users["dir1"]
        await set_config_value(w.db, key="food_card_rate_kobo", value="100000", updated_by=d.id)

        cy = await CY.load(w.db)                                               # nothing saved: the company default
        assert (cy.end, cy.start, cy.start_is_auto) == ((12, 10), (12, 11), True)

        waiting = PendingRateChange(setting_key="food_card_rate_kobo", current_value_kobo=100000, new_value_kobo=50000,
                                    effective_date=date(2027, 1, 1), created_by=d.id)
        w.db.add(waiting); await w.db.flush()

        today = date(2026, 12, 5)
        cy = await CY.save(w.db, year_end="12-10", year_start=None, actor_id=d.id)   # year ends 10 Dec, start follows
        assert (cy.end, cy.start, cy.start_is_auto) == ((12, 10), (12, 11), True)
        assert (await CY.load(w.db)).start == (12, 11)
        out = await CY.redate_scheduled(w.db, today=today, start=cy.start, actor_id=d.id)
        assert waiting.effective_date == date(2026, 12, 11)
        assert len(out["moved"]) == 1 and out["kept_because_customers_were_told"] == []

        cy = await CY.save(w.db, year_end="12-10", year_start="01-05", actor_id=d.id)  # the director picks a different start
        assert (cy.start, cy.start_is_auto) == ((1, 5), False)
        assert (await CY.load(w.db)).start == (1, 5)
        cy = await CY.save(w.db, year_end="06-30", year_start="", actor_id=d.id)       # blank: follows the year end again
        assert (cy.start, cy.start_is_auto) == ((7, 1), True)

        with pytest.raises(CY.CompanyYearError):
            await CY.save(w.db, year_end="13-40", year_start=None, actor_id=d.id)

        await w.db.rollback()
    run(go())


def test_a_change_customers_were_already_told_about_keeps_its_date():
    async def go():
        from app.models.settings import PendingRateChange
        from app.services import company_year as CY
        from app.services.settings_service import set_config_value
        w = await GW.build()
        d = w.users["dir1"]
        await set_config_value(w.db, key="food_card_rate_kobo", value="100000", updated_by=d.id)
        told = PendingRateChange(setting_key="food_card_rate_kobo", current_value_kobo=100000, new_value_kobo=50000,
                                 effective_date=date(2027, 1, 1), created_by=d.id, notified_at=datetime.now(timezone.utc))
        w.db.add(told); await w.db.flush()
        out = await CY.redate_scheduled(w.db, today=date(2026, 12, 5), start=(12, 11), actor_id=d.id)
        assert told.effective_date == date(2027, 1, 1)                          # not silently changed after people were told
        assert out["moved"] == [] and len(out["kept_because_customers_were_told"]) == 1
        await w.db.rollback()
    run(go())

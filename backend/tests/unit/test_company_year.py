"""The company year decides when a change that must wait for "next year" takes effect (it used to be a fixed 1 January)."""
from datetime import date

import pytest

from app.services import company_year as CY


def test_month_day_parsing():
    assert CY.parse_md("12-31") == (12, 31)
    assert CY.parse_md(" 01-01 ") == (1, 1)
    for bad in ("", None, "1-1", "12/31", "13-01", "00-10", "04-31", "02-30", "02-29", "Dec 31"):
        with pytest.raises(CY.CompanyYearError):
            CY.parse_md(bad)


def test_year_start_follows_the_day_after_the_year_end():
    assert CY.day_after((12, 31)) == (1, 1)
    assert CY.day_after((12, 10)) == (12, 11)
    assert CY.day_after((2, 28)) == (3, 1)
    assert CY.day_after((6, 30)) == (7, 1)


def test_default_year_ends_10_dec_and_starts_11_dec():
    assert CY.parse_md(CY.DEFAULT_END) == (12, 10)
    start = CY.day_after(CY.parse_md(CY.DEFAULT_END))
    assert start == (12, 11)
    assert CY.next_year_start(date(2026, 12, 9), start) == date(2026, 12, 11)    # two days of notice: this December
    assert CY.next_year_start(date(2026, 12, 11), start) == date(2027, 12, 11)   # a change made on the first day waits a year
    assert CY.next_year_start(date(2026, 3, 5), start) == date(2026, 12, 11)
    assert CY.next_year_start(date(2026, 12, 12), start) == date(2027, 12, 11)


def test_a_director_set_year_start_is_used():
    start = (12, 11)                                                              # year ends 10 Dec, new year starts 11 Dec
    assert CY.next_year_start(date(2026, 12, 9), start) == date(2026, 12, 11)    # two days of notice: this December
    assert CY.next_year_start(date(2026, 12, 10), start) == date(2027, 12, 11)   # one day is not enough notice
    assert CY.next_year_start(date(2026, 12, 11), start) == date(2027, 12, 11)
    assert CY.next_year_start(date(2026, 12, 12), start) == date(2027, 12, 11)
    assert CY.next_year_start(date(2026, 2, 1), start) == date(2026, 12, 11)
    mid = (7, 1)                                                                  # a July-to-June company year
    assert CY.next_year_start(date(2026, 12, 10), mid) == date(2027, 7, 1)
    assert CY.next_year_start(date(2026, 6, 20), mid) == date(2026, 7, 1)


def test_customers_always_get_at_least_two_clear_days():
    start = (1, 1)                                                                # a January start, to cross the New Year
    for d in (date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1)):
        assert (CY.next_year_start(d, start) - d).days >= CY.MIN_NOTICE_DAYS
    assert CY.next_year_start(date(2026, 12, 30), start) == date(2027, 1, 1)      # exactly two days: allowed
    assert CY.next_year_start(date(2026, 12, 31), start) == date(2028, 1, 1)      # one day: waits a year, nobody caught out


def test_a_leap_day_start_still_lands_on_a_real_day():
    assert CY.on_year(2027, (2, 28)) == date(2027, 2, 28)
    assert CY.on_year(2028, (3, 1)) == date(2028, 3, 1)

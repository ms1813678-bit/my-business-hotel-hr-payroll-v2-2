"""Article 125 as a warning (Main's queue item 4, 8 Dec 2026): fifteen days, six of them consecutive, never a block."""
from datetime import date, timedelta

from app.article_125 import (EFFECTIVE_FROM, Article125Warning, article_125, drawn_year, settled_year,
                             warning_for)


def test_fifteen_days_with_six_consecutive_raise_no_warning():
    days = [date(2026, 5, 1) + timedelta(days=n) for n in range(6)] + [date(2026, 8, 1) + timedelta(days=n) for n in range(9)]
    status = article_125(days)
    assert (status.days, status.longest_run) == (15, 9)
    assert status.warn is False and status.reasons == ()


def test_fewer_than_fifteen_days_warns_even_with_a_long_run():
    status = article_125([date(2026, 5, 1) + timedelta(days=n) for n in range(10)])
    assert status.days == 10 and status.longest_run == 10
    assert status.short is True and status.no_long_run is False
    assert status.reasons == ("fewer_than_15_days",)


def test_fifteen_days_without_six_consecutive_warns_too():
    days = []
    for month in (1, 3, 5):
        days += [date(2026, month, 1) + timedelta(days=n) for n in range(5)]
    status = article_125(days)
    assert (status.days, status.longest_run) == (15, 5)
    assert status.short is False and status.no_long_run is True
    assert status.reasons == ("no_6_consecutive_days",)


def test_a_day_recorded_twice_counts_once_and_breaks_nothing():
    days = [date(2026, 5, 1) + timedelta(days=n) for n in range(6)] + [date(2026, 5, 3)]
    assert article_125(days) == Article125Warning(6, 6)


def test_the_rule_does_not_reach_back_before_its_date():
    assert EFFECTIVE_FROM == date(2026, 12, 8)
    assert warning_for(None, 1, 2026, on=date(2026, 12, 7)) is None


def test_the_year_judged_is_the_leave_year_being_settled_not_today():
    # A clearance printed in January for someone who left in December is about that December's leave year
    # (reviewer 3 through Main, 8 Dec 2026).
    assert settled_year(date(2026, 12, 31), today=date(2027, 1, 10)) == 2026
    assert settled_year(None, today=date(2027, 1, 10)) == 2027


def test_a_cash_out_is_judged_on_the_year_it_draws_from():
    assert drawn_year(date(2027, 1, 10)) == 2027
    assert drawn_year(date(2027, 1, 10), 2026) == 2026

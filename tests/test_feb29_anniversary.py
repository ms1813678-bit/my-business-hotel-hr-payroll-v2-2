"""A 29 February birth or insurance date counts as 28 February in a year without one."""
from datetime import date

import pytest

from app.anniversary import anniversary_in_year, completed_years
from app.insurance_years_routes import _ten_on
from decimal import Decimal


def test_anniversary_of_29_feb_is_28_feb_in_a_common_year_and_29_feb_in_a_leap_year():
    assert anniversary_in_year(date(2000, 2, 29), 2027) == date(2027, 2, 28)
    assert anniversary_in_year(date(2000, 2, 29), 2028) == date(2028, 2, 29)
    assert anniversary_in_year(date(2000, 3, 1), 2027) == date(2027, 3, 1)


@pytest.mark.parametrize('day,years', [
    (date(2027, 2, 27), 26), (date(2027, 2, 28), 27), (date(2027, 3, 1), 27),   # common year: reached on 28 Feb
    (date(2028, 2, 28), 27), (date(2028, 2, 29), 28),                          # leap year: still 29 Feb
])
def test_completed_years_for_a_29_feb_birth(day, years):
    assert completed_years(date(2000, 2, 29), day) == years


def test_completed_years_for_an_ordinary_date_is_unchanged():
    assert completed_years(date(2000, 5, 10), date(2026, 5, 9)) == 25
    assert completed_years(date(2000, 5, 10), date(2026, 5, 10)) == 26


def test_the_existing_tier_helper_and_the_insurance_ten_year_day_use_the_same_rule():
    from app.department_workbook_tiers import completed_years as tier_years
    assert tier_years(date(2000, 2, 29), date(2027, 2, 28)) == 27
    assert _ten_on(Decimal('0'), date(2000, 2, 29)) == date(2010, 2, 28)
    assert _ten_on(Decimal('0'), date(2004, 2, 29)) == date(2014, 2, 28)
    assert _ten_on(Decimal('4'), date(2000, 2, 29)) == date(2006, 2, 28)
    assert _ten_on(Decimal('6'), date(2000, 2, 29)) == date(2004, 2, 29)     # leap target keeps 29 Feb


def test_the_preview_age_uses_the_shared_rule():
    import inspect, app.leave_preview_segments as m, app.department_workbook_tiers as t
    assert 'completed_years(born, last)' in inspect.getsource(m)
    assert 'completed_years(born, evaluated)' in inspect.getsource(t)

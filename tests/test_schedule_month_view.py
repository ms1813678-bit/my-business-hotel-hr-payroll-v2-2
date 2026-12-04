from datetime import date, timedelta

import pytest

from app import schedule_month_view as mv

# Week Sat 28 Nov 2026 to Fri 4 Dec 2026 straddles November and December.
WEEK = [date(2026, 11, 28) + timedelta(days=n) for n in range(7)]
KINDS = {1: mv.WEEKLY, 2: mv.NONE, 3: mv.MONTHLY}


def _kind(_db, dept):
    return KINDS[dept]


def _cells(_db, dept, start, end):
    # the loader may return the whole week, even dates outside the asked month
    return {10: set(WEEK), 11: {date(2026, 11, 28), date(2026, 11, 29)}}


def _employees(_db, dept, start, end):
    return [10, 11]


def test_week_dates_are_sat_to_fri():
    assert WEEK[0].strftime("%A") == "Saturday" and WEEK[-1].strftime("%A") == "Friday"


def test_only_the_months_own_days_count():
    nov = mv.schedule_days_for_month(None, 1, date(2026, 11, 1), date(2026, 11, 30), cell_loader=_cells, kind_resolver=_kind)
    dec = mv.schedule_days_for_month(None, 1, date(2026, 12, 1), date(2026, 12, 31), cell_loader=_cells, kind_resolver=_kind)
    assert nov[10] == set(WEEK[:3])          # 28, 29, 30 Nov
    assert dec[10] == set(WEEK[3:])          # 1 to 4 Dec
    assert nov[11] == {date(2026, 11, 28), date(2026, 11, 29)} and dec[11] == set()


def test_missing_days_listed_for_the_month_only():
    # December needs cells only for December days: employee 10 lacks 5..31 Dec, not the November days
    dec = mv.missing_schedule_days(None, 1, date(2026, 12, 1), date(2026, 12, 7), cell_loader=_cells, kind_resolver=_kind,
                                   employee_loader=_employees)
    assert dec[10] == [date(2026, 12, 5), date(2026, 12, 6), date(2026, 12, 7)]
    assert dec[11] == [date(2026, 12, d) for d in range(1, 8)]
    # November end: employee 10 is complete for 28 to 30 Nov, employee 11 lacks 30 Nov
    nov = mv.missing_schedule_days(None, 1, date(2026, 11, 28), date(2026, 11, 30), cell_loader=_cells, kind_resolver=_kind,
                                   employee_loader=_employees)
    assert nov == {11: [date(2026, 11, 30)]}


def test_management_and_security_are_not_asked_for_weekly_cells():
    for dept in (2, 3):
        assert mv.schedule_days_for_month(None, dept, date(2026, 12, 1), date(2026, 12, 31), cell_loader=_cells,
                                          kind_resolver=_kind) == {}
        assert mv.missing_schedule_days(None, dept, date(2026, 12, 1), date(2026, 12, 31), cell_loader=_cells,
                                        kind_resolver=_kind, employee_loader=_employees) == {}


def test_bad_range_and_unbound_seams():
    with pytest.raises(ValueError):
        mv.month_days(date(2026, 12, 2), date(2026, 12, 1))
    with pytest.raises(NotImplementedError):
        mv.missing_schedule_days(None, 1, date(2026, 12, 1), date(2026, 12, 31))

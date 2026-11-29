"""Computed six-month classification: calendar arithmetic and never-guess gaps.

Writer default, pinned here: the boundary is the hire date plus six calendar
months with the day clamped to the target month's last day, and the service end
counts as under six months per is_under_six_months (both days counted).
"""
import inspect
from datetime import date

from app.leave_termination_evidence import read_termination_evidence, six_month_boundary_date


def test_boundary_is_hire_date_plus_six_calendar_months():
    assert six_month_boundary_date(date(2025, 11, 25), date(2025, 12, 31)) == date(2026, 5, 25)
    assert six_month_boundary_date(date(2025, 12, 10), date(2026, 3, 1)) == date(2026, 6, 10)
    assert six_month_boundary_date(date(2026, 1, 31), date(2026, 7, 1)) == date(2026, 7, 31)


def test_short_month_and_leap_year_days_are_clamped():
    assert six_month_boundary_date(date(2026, 8, 31), date(2027, 1, 1)) == date(2027, 2, 28)
    assert six_month_boundary_date(date(2023, 8, 31), date(2024, 1, 1)) == date(2024, 2, 29)


def test_equality_is_not_under_six_months():
    boundary = six_month_boundary_date(date(2025, 9, 15), date(2026, 3, 15))
    assert boundary == date(2026, 3, 15)
    assert (date(2026, 3, 15) < boundary) is False
    assert (date(2026, 3, 14) < boundary) is True


def test_unusable_dates_never_produce_a_boundary():
    assert six_month_boundary_date(None, date(2026, 3, 15)) is None
    assert six_month_boundary_date(date(2026, 2, 25), None) is None
    assert six_month_boundary_date(date(2026, 4, 1), date(2026, 3, 15)) is None
    assert six_month_boundary_date('2026-02-25', date(2026, 3, 15)) is None


def test_the_screen_cannot_supply_or_override_the_boundary():
    assert 'six_month_boundary' not in inspect.signature(read_termination_evidence).parameters


def test_first_and_last_day_are_both_counted_for_everyone():
    from app.leave_termination_evidence import is_under_six_months, six_months_completed_on
    # hire 1 Jan: 1 Jan .. 30 Jun inclusive is exactly six months, so it is NOT under.
    assert six_months_completed_on(date(2026, 1, 1), date(2026, 12, 31)) == date(2026, 6, 30)
    assert is_under_six_months(date(2026, 1, 1), date(2026, 6, 30)) is False
    assert is_under_six_months(date(2026, 1, 1), date(2026, 6, 29)) is True
    assert is_under_six_months(date(2026, 1, 1), date(2026, 7, 1)) is False
    # equality case used by the old strict rule: hire 15 Sep, last day 14 Mar is exactly six months
    assert is_under_six_months(date(2025, 9, 15), date(2026, 3, 14)) is False
    assert is_under_six_months(date(2025, 9, 15), date(2026, 3, 13)) is True
    # clamped month ends and leap years
    assert is_under_six_months(date(2026, 8, 31), date(2027, 2, 27)) is False   # boundary 28 Feb, done 27 Feb
    assert is_under_six_months(date(2026, 8, 31), date(2027, 2, 26)) is True
    assert is_under_six_months(date(2023, 8, 31), date(2024, 2, 28)) is False   # boundary 29 Feb
    assert is_under_six_months(date(2023, 8, 31), date(2024, 2, 27)) is True
    # a first-day leaver is under six months
    assert is_under_six_months(date(2026, 1, 1), date(2026, 1, 1)) is True


def test_unusable_dates_stay_unknown_not_under():
    from app.leave_termination_evidence import is_under_six_months, six_months_completed_on
    assert is_under_six_months(None, date(2026, 3, 1)) is None
    assert is_under_six_months(date(2026, 4, 1), date(2026, 3, 1)) is None
    assert six_months_completed_on('2026-01-01', date(2026, 3, 1)) is None


def test_evidence_uses_the_shared_inclusive_function():
    source = inspect.getsource(read_termination_evidence)
    assert 'is_under_six_months(' in source and 'end_work_date<boundary' not in source

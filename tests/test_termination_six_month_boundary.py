"""Computed six-month classification: calendar arithmetic and never-guess gaps.

Writer default, pinned here: the boundary is the hire date plus six calendar
months with the day clamped to the target month's last day, and the service end
counts as under six months only when it falls strictly before that boundary.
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

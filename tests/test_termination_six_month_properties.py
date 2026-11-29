"""Property tests: six-month classification vs the calendar clamp.

The example pins live in test_termination_six_month_boundary.py. This file
sweeps hire dates and last-work-days and proves the invariants of the
inclusive counting rule (both the hire day and the last work day counted,
for all employees) against an independent reference implementation, plus the
exact one-day shift versus the old strict rule (end < boundary).
Pure functions only; no DB.
"""
from calendar import monthrange
from datetime import date, timedelta

import pytest

from app.leave_termination_evidence import (
    is_under_six_months,
    six_month_boundary_date,
    six_months_completed_on,
)

ONE_DAY = timedelta(days=1)


def hire_sweep():
    """Hire dates stressing the clamp: every month, day 1, 15, and each of 28..31
    that exists, across a leap and a non-leave February window."""
    out = []
    for year in (2023, 2024, 2025, 2026):
        for month in range(1, 13):
            last = monthrange(year, month)[1]
            for day in (1, 15, 27, 28, 29, 30, 31):
                if day <= last:
                    out.append(date(year, month, day))
    return out


HIRES = hire_sweep()


def reference_six_months_completed_on(hire):
    """Independent reference: iterate six calendar months forward from the hire
    date, clamping the day to each target month's length; the six months are
    complete on the day before that date (both ends counted)."""
    year, month, day = hire.year, hire.month, hire.day
    month += 6
    year += (month - 1) // 12
    month = (month - 1) % 12 + 1
    day = min(day, monthrange(year, month)[1])
    return date(year, month, day) - ONE_DAY


def reference_is_under(hire, last):
    done = reference_six_months_completed_on(hire)
    # both hire day and last day counted: exactly six months on `done`
    return last < done


@pytest.mark.parametrize('hire', HIRES)
def test_completed_on_is_always_the_day_before_the_boundary(hire):
    last = hire + timedelta(days=400)
    boundary = six_month_boundary_date(hire, last)
    done = six_months_completed_on(hire, last)
    assert boundary is not None and done is not None
    assert done + ONE_DAY == boundary


@pytest.mark.parametrize('hire', HIRES)
def test_classification_matches_independent_reference(hire):
    done = six_months_completed_on(hire, hire + timedelta(days=400))
    for delta in range(0, 220, 7):
        last = hire + timedelta(days=delta)
        assert is_under_six_months(hire, last) is reference_is_under(hire, last), (hire, last)
    for last in (done - ONE_DAY, done, done + ONE_DAY):
        assert is_under_six_months(hire, last) is reference_is_under(hire, last), (hire, last)


@pytest.mark.parametrize('hire', HIRES)
def test_classification_flips_exactly_once_and_is_monotone(hire):
    last = hire + timedelta(days=400)
    done = six_months_completed_on(hire, last)
    # the day before `done` is under; `done` itself is not; nothing after is under
    assert is_under_six_months(hire, done - ONE_DAY) is True
    assert is_under_six_months(hire, done) is False
    for delta in (0, 1, 2, 30, 60):
        assert is_under_six_months(hire, done + timedelta(days=delta)) is False
    # monotone: scanning forward from hire, once not under, never under again
    states = [is_under_six_months(hire, hire + timedelta(days=d)) for d in range(0, 220)]
    assert all(a or not b for a, b in zip(states, states[1:])), hire


@pytest.mark.parametrize('hire', HIRES)
def test_same_day_leaver_is_always_under_six_months(hire):
    assert is_under_six_months(hire, hire) is True


@pytest.mark.parametrize('hire', HIRES)
def test_inclusive_rule_is_exactly_one_day_softer_than_the_old_strict_rule(hire):
    """Old rule: under when last < boundary. New rule: under when last < boundary - 1.
    The two must differ on exactly one day: last == boundary - 1 (exactly six months
    with both ends counted), which the new rule classifies as NOT under."""
    last = hire + timedelta(days=400)
    boundary = six_month_boundary_date(hire, last)
    differing = [d for d in range(0, 220)
                 if (hire + timedelta(days=d) < boundary) != is_under_six_months(hire, hire + timedelta(days=d))]
    assert differing == [(boundary - ONE_DAY - hire).days], hire


@pytest.mark.parametrize('hire', HIRES)
def test_six_inclusive_months_span_exactly_six_calendar_months_of_days(hire):
    """Counting both ends, hire..done must cover exactly the days of the six calendar
    months starting at hire: hire..boundary exclusive == hire..done inclusive."""
    last = hire + timedelta(days=400)
    boundary = six_month_boundary_date(hire, last)
    done = six_months_completed_on(hire, last)
    assert (done - hire).days + 1 == (boundary - hire).days
    expected = 0
    year, month = hire.year, hire.month
    for _ in range(6):
        expected += monthrange(year, month)[1]
        month += 1
        if month == 13:
            year, month = year + 1, 1
    # unclamped hires (day <= 28) span exactly six full calendar months of days
    if hire.day <= 28:
        assert (boundary - hire).days == expected, hire


@pytest.mark.parametrize('bad_hire,bad_last', [
    (None, date(2026, 3, 1)), (date(2026, 3, 1), None),
    ('2026-01-01', date(2026, 3, 1)), (date(2026, 3, 1), '2026-03-01'),
    (date(2026, 4, 1), date(2026, 3, 1)),
])
def test_unusable_inputs_stay_unknown(bad_hire, bad_last):
    assert six_month_boundary_date(bad_hire, bad_last) is None
    assert six_months_completed_on(bad_hire, bad_last) is None
    assert is_under_six_months(bad_hire, bad_last) is None

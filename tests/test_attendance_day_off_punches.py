"""Pins of CURRENT behavior when someone punches on a weekly day off or a public holiday. Synthetic data, no product change.
The reconciliation has no weekly-rest or holiday concept (leave_holidays is not read here): a day with punches becomes an
ordinary day, a day without punches creates no row at all. Any day-off or holiday rule is Mo's decision."""
import inspect
from datetime import date, datetime

import pytest

from app import attendance_reconciliation as R
from tests.test_attendance_calendar_edges import build, days, wide

WEEK_START = date(2026, 11, 2)   # Monday
PATTERN = wide(91, "08:00", "16:00")


def punches(*day_numbers):
    out = []
    for d in day_numbers:
        out += [datetime(2026, 11, d, 8, 2), datetime(2026, 11, d, 16, 1)]
    return out


@pytest.mark.parametrize("day_number", range(2, 9))
def test_a_punch_on_any_weekday_including_friday_and_saturday_is_an_ordinary_ready_day(day_number):
    result = days(build(WEEK_START, date(2026, 11, 8), punches(day_number), PATTERN))
    assert list(result) == [date(2026, 11, day_number)]
    only = result[date(2026, 11, day_number)]
    assert (only["status"], only["issues"], only["worked_minutes"]) == ("ready_for_review", [], 479)


def test_days_without_punches_create_no_row_so_a_normal_day_off_is_silent():
    result = days(build(WEEK_START, date(2026, 11, 8), punches(2, 6, 7), PATTERN))
    assert sorted(d.day for d in result) == [2, 6, 7]


def test_extra_work_on_the_day_off_is_not_marked_as_day_off_work():
    # CURRENT: nothing tells HR the person worked on a rest day or holiday; the rows are identical to normal days.
    result = days(build(WEEK_START, date(2026, 11, 8), punches(2, 6), PATTERN))
    assert {k: (v["status"], tuple(v["issues"])) for k, v in result.items()} == {
        date(2026, 11, 2): ("ready_for_review", ()), date(2026, 11, 6): ("ready_for_review", ())}


def test_reconciliation_does_not_read_any_rest_day_or_holiday_data():
    source = inspect.getsource(R).lower()
    assert "holiday" not in source and "weekday()" not in source and "weekly" not in source

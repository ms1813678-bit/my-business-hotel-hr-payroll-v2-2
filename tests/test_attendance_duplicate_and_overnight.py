"""Pins of CURRENT behavior: same-minute duplicate punches never add hours (and are flagged for HR), and an overnight
shift crossing midnight is one day on its START date. Synthetic data, no product change."""
from datetime import date, datetime

import pytest

from tests.test_attendance_calendar_edges import NIGHT, build, days, wide

DAY = date(2026, 11, 10)


def t(h, m=0, s=0):
    return datetime(2026, 11, 10, h, m, s)


def one(punches, pattern=None):
    result = days(build(DAY, DAY, punches, pattern or wide(91, "08:00", "16:00")))
    assert list(result) == [DAY]
    return result[DAY]


@pytest.mark.parametrize("punches", [
    [t(8), t(8), t(16)],                 # duplicate in
    [t(8), t(16), t(16)],                # duplicate out
    [t(8), t(8), t(16), t(16)],          # both
])
def test_exact_duplicate_punch_adds_no_hours_and_is_flagged(punches):
    p = one(punches)
    assert p["worked_minutes"] == 480 and p["issues"] == ["duplicate_fingerprint_events"] and p["status"] == "needs_review"
    assert (p["first_clock_in"], p["last_clock_out"]) == (t(8), t(16))


def test_only_two_identical_punches_give_no_worked_time_not_a_negative_or_zero_day():
    p = one([t(8), t(8)])
    assert p["worked_minutes"] is None and p["status"] == "needs_review"
    assert {"duplicate_fingerprint_events", "incomplete_attendance_endpoints"} <= set(p["issues"])


def test_same_minute_with_different_seconds_is_not_called_a_duplicate_but_the_odd_count_is_alerted():
    # CURRENT: only identical timestamps count as duplicates. The workbook reader keeps minute resolution, so this
    # only happens with seconds-bearing data (the punch review screen flags that file separately as ambiguous).
    p = one([t(8, 0, 10), t(8, 0, 40), t(16)])
    assert p["issues"] == ["odd_fingerprint_punch_count"] and p["worked_minutes"] == 479 and p["first_clock_in"] == t(8, 0, 10)   # 3 distinct timestamps


def test_overnight_shift_crossing_midnight_is_one_day_on_its_start_date():
    punches = [datetime(2026, 11, 10, 23, 2), datetime(2026, 11, 11, 7, 4)]
    result = days(build(DAY, date(2026, 11, 11), punches, NIGHT))
    assert list(result) == [DAY]
    p = result[DAY]
    assert p["worked_minutes"] == 482 and p["status"] == "ready_for_review"
    assert p["scheduled_end_at"] == datetime(2026, 11, 11, 7)


def test_overnight_shift_with_a_duplicate_morning_punch_still_one_day_and_flagged():
    punches = [datetime(2026, 11, 10, 23, 2), datetime(2026, 11, 11, 7, 4), datetime(2026, 11, 11, 7, 4)]
    result = days(build(DAY, date(2026, 11, 11), punches, NIGHT))
    assert list(result) == [DAY] and result[DAY]["issues"] == ["duplicate_fingerprint_events"]
    assert result[DAY]["worked_minutes"] == 482


# ---- reviewer 7 survivors MX3 and MX4 ----
from datetime import time, timedelta  # noqa: E402

from app.attendance_reconciliation import build_monthly_reconciliation_proposals, work_date_for_punch  # noqa: E402
from tests.test_attendance_calendar_edges import pat  # noqa: E402


@pytest.mark.parametrize("start,punch,expected_offset", [
    # shift start 23:00: a punch 6 to 12 hours BEFORE the start stays on its own calendar date
    (time(23), datetime(2026, 11, 5, 13, 0), 0),     # 10 h before
    (time(23), datetime(2026, 11, 5, 17, 30), 0),    # 5.5 h before
    (time(23), datetime(2026, 11, 5, 11, 0), 0),     # exactly 12 h before: not "more than 12"
    (time(23), datetime(2026, 11, 5, 10, 59), -1),   # 12 h 01 before: belongs to the shift that started the day before
    # shift start 07:00: a punch AFTER the start stays on its own date up to fourteen hours, then rolls to the next
    # day. Main, 9 Dec 2026: the shift that started keeps the punch with a two-hour margin past the twelve hours.
    (time(7), datetime(2026, 11, 5, 13, 0), 0),      # 6 h after
    (time(7), datetime(2026, 11, 5, 18, 59), 0),     # 11 h 59 after
    (time(7), datetime(2026, 11, 5, 19, 0), 0),      # exactly 12 h after
    (time(7), datetime(2026, 11, 5, 19, 1), 0),      # 12 h 01 after, inside the two-hour margin
    (time(7), datetime(2026, 11, 5, 21, 0), 0),      # exactly 14 h after, the margin's edge
    (time(7), datetime(2026, 11, 5, 21, 1), 1),      # 14 h 01 after
    (time(7), datetime(2026, 11, 5, 7, 0), 0),
])
def test_work_date_for_punch_keeps_twelve_hours_before_the_start_and_fourteen_after(start, punch, expected_offset):
    assert work_date_for_punch(punch, start) == punch.date() + timedelta(days=expected_offset)


def test_a_morning_out_of_a_night_shift_is_not_a_new_day_when_a_morning_shift_also_exists():
    # Reviewer 7 MX4: NIGHT 23:00-07:00 and MORNING 07:00-15:00 both exist. The 07:03 OUT of the night shift also fits the
    # morning shift's start window, but it must not open a spurious second day (Nov 5).
    patterns = [pat(21, "23:00", "07:00"), pat(22, "07:00", "15:00")]
    result = build_monthly_reconciliation_proposals(
        employees=[{"id": 1, "department_id": 2}], period_start=date(2026, 11, 1), period_end=date(2026, 11, 8),
        program_events=[], fingerprint_events=[{"employee_id": 1, "punch_at": p} for p in
                                               (datetime(2026, 11, 4, 23, 2), datetime(2026, 11, 5, 7, 3))],
        patterns_by_department={2: patterns}, security_assignments=[], security_department_id=99, security_approved_dates=set())
    rows = {item["proposal"]["work_date"]: item["proposal"] for item in result}
    assert list(rows) == [date(2026, 11, 4)]
    assert rows[date(2026, 11, 4)]["status"] == "ready_for_review" and rows[date(2026, 11, 4)]["worked_minutes"] == 481

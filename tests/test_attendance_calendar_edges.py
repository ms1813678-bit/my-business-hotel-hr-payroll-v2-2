"""Pins for CURRENT attendance reconciliation behavior at calendar edges (synthetic data, no product change):
month, year and leap-day boundaries with a night shift, hire/leave inside the month, and Friday.
No rule about holidays or Friday exists in the code or in Mo's decided rules; the Friday test only pins that
Friday is treated like any other day, so a future rule has to change this test on purpose."""
from datetime import date, datetime, time

import pytest

from app.attendance_reconciliation import build_monthly_reconciliation_proposals


def pat(identifier, start, end):
    return {"id": identifier, "name": str(identifier), "start_time": time.fromisoformat(start),
            "end_time": time.fromisoformat(end), "match_before_minutes": 60, "match_after_minutes": 60}


NIGHT = pat(21, "23:00", "07:00")
DAY = pat(91, "08:00", "16:00")


def build(period_start, period_end, punches, pattern=NIGHT, employee=None):
    return build_monthly_reconciliation_proposals(
        employees=[employee or {"id": 1, "department_id": 2}],
        period_start=period_start, period_end=period_end, program_events=[],
        fingerprint_events=[{"employee_id": 1, "punch_at": p} for p in punches],
        patterns_by_department={2: [pattern]}, security_assignments=[],
        security_department_id=99, security_approved_dates=set())


def days(result):
    return {item["proposal"]["work_date"]: item["proposal"] for item in result}


@pytest.mark.parametrize("last_day,first_next", [
    (date(2026, 11, 30), date(2026, 12, 1)),    # month end
    (date(2026, 12, 31), date(2027, 1, 1)),     # year end
    (date(2028, 2, 29), date(2028, 3, 1)),      # leap day
    (date(2027, 2, 28), date(2027, 3, 1)),      # non-leap February
])
def test_night_shift_on_last_day_keeps_its_morning_out_on_the_starting_day(last_day, first_next):
    punches = [datetime.combine(last_day, time(23, 5)), datetime.combine(first_next, time(7, 3))]
    result = days(build(last_day.replace(day=1), last_day, punches))
    assert max(result) == last_day              # nothing is created in the next month or year
    assert result[last_day]["worked_minutes"] == 478
    assert result[last_day]["scheduled_end_at"] == datetime.combine(first_next, time(7, 0))
    assert result[last_day]["status"] == "ready_for_review"


def test_next_month_period_does_not_count_the_previous_nights_morning_punch_as_a_new_day():
    # Period starts on the 1st: the 07:03 out belongs to the shift that began on the 30th (outside this period).
    result = days(build(date(2026, 12, 1), date(2026, 12, 31),
                        [datetime(2026, 11, 30, 23, 5), datetime(2026, 12, 1, 7, 3)]))
    assert date(2026, 12, 1) not in result or result[date(2026, 12, 1)]["worked_minutes"] is None
    assert not any(p["worked_minutes"] for p in result.values())


def test_hired_mid_month_has_no_days_before_hire_date():
    employee = {"id": 1, "department_id": 2, "hire_date": date(2026, 11, 15)}
    punches = [datetime(2026, 11, 14, 8, 0), datetime(2026, 11, 14, 16, 0),
               datetime(2026, 11, 15, 8, 0), datetime(2026, 11, 15, 16, 0)]
    result = days(build(date(2026, 11, 1), date(2026, 11, 30), punches, DAY, employee))
    assert date(2026, 11, 14) not in result and result[date(2026, 11, 15)]["worked_minutes"] == 480
    assert min(result) >= date(2026, 11, 15)


def test_left_mid_month_last_service_day_included_next_day_excluded_and_night_out_after_leaving_kept():
    employee = {"id": 1, "department_id": 2, "hire_date": date(2026, 1, 1),
                "service_periods": [{"start_date": date(2026, 1, 1), "end_date": date(2026, 11, 10)}]}
    punches = [datetime(2026, 11, 10, 23, 5), datetime(2026, 11, 11, 7, 3), datetime(2026, 11, 11, 23, 5)]
    result = days(build(date(2026, 11, 1), date(2026, 11, 30), punches, NIGHT, employee))
    assert max(result) == date(2026, 11, 10)
    assert result[date(2026, 11, 10)]["worked_minutes"] == 478
    assert date(2026, 11, 11) not in result


def test_friday_is_treated_like_any_other_day_no_weekday_or_holiday_rule_exists():
    friday = date(2026, 11, 27)
    assert friday.weekday() == 4
    result = days(build(friday, friday, [datetime(2026, 11, 27, 8, 0), datetime(2026, 11, 27, 16, 0)], DAY))
    assert result[friday]["worked_minutes"] == 480 and result[friday]["status"] == "ready_for_review"


def wide(identifier, start, end):
    item = pat(identifier, start, end)
    item["match_before_minutes"] = item["match_after_minutes"] = 120
    return item


@pytest.mark.parametrize("first_in,last_out", [
    (datetime(2026, 11, 10, 6, 10), datetime(2026, 11, 10, 16, 0)),    # 110 minutes early, same calendar day
    (datetime(2026, 11, 10, 9, 50), datetime(2026, 11, 10, 17, 0)),    # 110 minutes late
])
def test_early_and_late_arrival_inside_the_margin_stay_on_the_same_work_date(first_in, last_out):
    result = days(build(date(2026, 11, 10), date(2026, 11, 10), [first_in, last_out], wide(91, "08:00", "16:00")))
    assert set(result) == {date(2026, 11, 10)} and result[date(2026, 11, 10)]["status"] == "ready_for_review"

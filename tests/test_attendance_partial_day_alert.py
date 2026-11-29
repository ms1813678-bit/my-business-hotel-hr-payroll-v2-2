"""Mo, 29 Nov 2026 9:12:43, answer '3' to the partial-day question: alert for an odd punch count AND for any day shorter
than the shift by more than 2 hours. Alert only: no calculation changes and HR still approves."""
from datetime import date, datetime

import pytest

from tests.test_attendance_calendar_edges import build, wide

DAY = date(2026, 11, 10)
SHIFT = wide(91, "08:00", "16:00")      # 8 hours
ODD, SHORT = "odd_fingerprint_punch_count", "short_day_over_two_hours"


def t(h, m=0):
    return datetime(2026, 11, 10, h, m)


def one(punches):
    result = build(DAY, DAY, punches, SHIFT)
    assert len(result) == 1
    return result[0]["proposal"]


def test_mos_example_three_punches_alert_and_the_calculation_is_unchanged():
    p = one([t(8), t(12), t(16)])
    assert p["issues"] == [ODD] and p["status"] == "needs_review" and p["worked_minutes"] == 480


def test_mos_example_two_punches_at_8_and_9_30_alert_as_a_short_day():
    p = one([t(8), t(9, 30)])
    assert p["issues"] == [SHORT] and p["status"] == "needs_review" and p["worked_minutes"] == 90


@pytest.mark.parametrize("out,alert", [((14, 0), False), ((13, 59), True), ((14, 1), False), ((13, 0), True)])
def test_the_two_hour_boundary_exactly_two_hours_short_is_no_alert_one_minute_more_is(out, alert):
    # 8h shift: working 6h00 (out 14:00) is exactly 2h short = no alert; 5h59 (13:59) is just over 2h short = alert.
    p = one([t(8), t(*out)])
    assert (SHORT in p["issues"]) is alert
    assert p["status"] == ("needs_review" if alert else "ready_for_review")


def test_a_full_day_and_a_longer_day_are_not_alerted():
    assert one([t(8), t(16)])["issues"] == [] and one([t(8), t(18)])["issues"] == []


def test_four_punches_are_not_odd_and_a_lone_punch_has_only_its_own_existing_alert():
    assert one([t(8), t(12), t(13), t(16)])["issues"] == []
    assert one([t(8)])["issues"] == ["incomplete_attendance_endpoints", "only_one_fingerprint_event"]


def test_three_punches_that_also_make_a_short_day_give_both_alerts():
    assert one([t(8), t(9), t(10)])["issues"] == [ODD, SHORT]


def test_an_overnight_shift_uses_its_own_length_for_the_short_day_alert():
    night = wide(21, "23:00", "07:00")
    result = build(date(2026, 11, 4), date(2026, 11, 4), [datetime(2026, 11, 4, 23, 0), datetime(2026, 11, 5, 4, 59)], night)
    assert SHORT in result[0]["proposal"]["issues"]          # 5h59 of 8h
    result = build(date(2026, 11, 4), date(2026, 11, 4), [datetime(2026, 11, 4, 23, 0), datetime(2026, 11, 5, 5, 0)], night)
    assert SHORT not in result[0]["proposal"]["issues"]      # exactly 6h of 8h


def test_an_exact_duplicate_punch_is_not_counted_toward_the_odd_alert():
    assert one([t(8), t(8), t(16)])["issues"] == ["duplicate_fingerprint_events"]          # 2 different times: even
    assert one([t(8), t(8), t(12), t(16)])["issues"] == ["duplicate_fingerprint_events", ODD]   # 3 different times: odd

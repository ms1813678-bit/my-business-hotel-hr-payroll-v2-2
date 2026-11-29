"""Mo's decision, 29 Nov 2026 9:11:44 (answer '1' to the blank-day question): adopt the fix. A day with no punches gets no
blank 'needs review' row when the next day has valid punches; stray punches outside the shift stay visible."""
from datetime import date, datetime

from tests.test_attendance_calendar_edges import DAY, build, days


def test_mos_example_punches_on_3_and_5_november_with_4_off_give_exactly_two_rows():
    punches = [datetime(2026, 11, d, h, m) for d, (h1, m1, h2, m2) in ((3, (8, 2, 16, 1)), (5, (8, 0, 16, 3)))
               for h, m in ((h1, m1), (h2, m2))]
    result = days(build(date(2026, 11, 1), date(2026, 11, 8), punches, DAY))
    assert sorted(k.day for k in result) == [3, 5]
    assert all(v["status"] == "ready_for_review" and not v["issues"] for v in result.values())


def test_the_same_month_with_a_stray_evening_punch_on_the_4th_keeps_that_punch_visible():
    punches = [datetime(2026, 11, 3, 8, 2), datetime(2026, 11, 3, 16, 1), datetime(2026, 11, 4, 22, 0),
               datetime(2026, 11, 5, 8, 0), datetime(2026, 11, 5, 16, 3)]
    result = days(build(date(2026, 11, 1), date(2026, 11, 8), punches, DAY))
    assert 4 in {k.day for k in result}
    assert result[date(2026, 11, 4)]["status"] == "needs_review"


def _with_stray(minute_after_window):
    # DAY is 08:00-16:00, so the evidence window of the 5th ends at 18:00.
    punches = [datetime(2026, 11, 5, 8, 0), datetime(2026, 11, 5, 16, 0), datetime(2026, 11, 5, 18, minute_after_window)]
    return {k.day: v["status"] for k, v in days(build(date(2026, 11, 1), date(2026, 11, 8), punches, DAY)).items()}


def test_a_punch_exactly_at_shift_end_plus_120_minutes_is_absorbed_and_one_minute_later_stays_visible():
    assert set(_with_stray(0)) == {5}
    assert _with_stray(1)[4] == "needs_review"

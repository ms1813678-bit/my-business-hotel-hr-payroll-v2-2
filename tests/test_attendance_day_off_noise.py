"""Defect pin (found 29 Nov 2026 at tip 778f5d0): a day with no punches gets a needs_review row
('fingerprint_shift_unmatched_or_ambiguous') whenever the NEXT calendar day has punches, even when those punches
are already matched to that next day's own shift. Result: one empty review row before every worked day that follows
a day off. This file states the intended behavior; it fails without the fix patch."""
from datetime import date, datetime, time

from tests.test_attendance_calendar_edges import DAY, NIGHT, build, days


def test_day_off_before_a_worked_day_creates_no_review_row():
    result = build(date(2026, 11, 1), date(2026, 11, 30), [datetime(2026, 11, 5, 8, 0), datetime(2026, 11, 5, 16, 0)], DAY)
    assert set(days(result)) == {date(2026, 11, 5)}


def test_each_worked_day_is_listed_once_and_days_off_between_are_not():
    punches = [datetime(2026, 11, d, h, 0) for d in (3, 6) for h in (8, 16)]
    assert set(days(build(date(2026, 11, 1), date(2026, 11, 8), punches, DAY))) == {date(2026, 11, 3), date(2026, 11, 6)}


def test_a_really_unmatched_punch_still_gets_its_review_row():
    result = days(build(date(2026, 11, 1), date(2026, 11, 8), [datetime(2026, 11, 5, 3, 0)], DAY))
    assert result and all(p["status"] == "needs_review" for p in result.values())


def test_night_shift_morning_out_is_still_not_a_new_day():
    result = days(build(date(2026, 11, 1), date(2026, 11, 8), [datetime(2026, 11, 4, 23, 5), datetime(2026, 11, 5, 7, 3)], NIGHT))
    assert set(result) == {date(2026, 11, 4)} and result[date(2026, 11, 4)]["worked_minutes"] == 478


def _case(extra):
    punches = [datetime(2026, 11, 5, 8, 0), datetime(2026, 11, 5, 16, 0)] + ([extra] if extra else [])
    return {k.day: (v["status"], tuple(v["issues"]), v["worked_minutes"])
            for k, v in days(build(date(2026, 11, 1), date(2026, 11, 8), punches, DAY)).items()}


def test_a_stray_punch_late_at_night_on_a_matched_day_is_not_silently_lost():
    # Reviewer 7 finding: the fix must not hide a stray punch outside the matched shift's own evidence window.
    result = _case(datetime(2026, 11, 5, 23, 30))
    assert result[5] == ("ready_for_review", (), 480)
    assert result[4] == ("needs_review", ("fingerprint_shift_unmatched_or_ambiguous",), None)   # the stray stays visible


def test_a_stray_just_after_the_evidence_window_is_visible_and_just_inside_is_part_of_the_day():
    assert _case(datetime(2026, 11, 5, 18, 0))[5] == ("needs_review", ("odd_fingerprint_punch_count",), 600)   # 16:00 + 120 min is inside (3 punches = odd alert, Mo 29 Nov 9:12:43)
    assert 4 not in _case(datetime(2026, 11, 5, 18, 0))
    outside = _case(datetime(2026, 11, 5, 18, 1))
    assert outside[5] == ("ready_for_review", (), 480) and outside[4][0] == "needs_review"


def test_a_stray_just_before_the_window_is_visible_too():
    result = _case(datetime(2026, 11, 5, 5, 59))
    assert 4 in result and result[4][0] == "needs_review"


def test_the_same_clean_day_has_no_extra_row():
    assert set(_case(None)) == {5}


def test_punches_of_a_matched_day_just_after_the_period_end_do_not_create_a_row_inside_the_period():
    # Reviewer 7 MB4: the matched window must be recorded even when its work date is outside the period.
    result = days(build(date(2026, 11, 1), date(2026, 11, 5), [datetime(2026, 11, 6, 8, 0), datetime(2026, 11, 6, 16, 0)], DAY))
    assert result == {}


# Moved here from patch A: it pins the Finding 1 fix (no phantom row for the day before a first night shift).
def test_night_shift_out_up_to_two_hours_after_the_end_still_belongs_to_the_starting_day():
    result = days(build(date(2026, 11, 1), date(2026, 11, 4),
                        [datetime(2026, 11, 3, 23, 0), datetime(2026, 11, 4, 8, 50)], NIGHT))
    assert set(result) == {date(2026, 11, 3)} and result[date(2026, 11, 3)]["worked_minutes"] == 590

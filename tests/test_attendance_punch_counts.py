"""Pins of CURRENT reconciliation behavior for one, two (inside the margin), three, four and five punches in one day.
Synthetic data, no product change. Policy questions found while pinning are listed in the test names that say 'current'."""
from datetime import date, datetime

import pytest

from tests.test_attendance_calendar_edges import build, wide

DAY = date(2026, 11, 10)


def t(h, m=0):
    return datetime(2026, 11, 10, h, m)


def one(punches):
    result = build(DAY, DAY, punches, wide(91, "08:00", "16:00"))
    assert len(result) == 1
    return result[0]["proposal"]


def test_single_punch_needs_review_and_no_clock_out_is_invented():
    p = one([t(8)])
    assert p["status"] == "needs_review" and p["last_clock_out"] is None and p["worked_minutes"] is None
    assert p["issues"] == ["incomplete_attendance_endpoints", "only_one_fingerprint_event"]


def test_two_punches_inside_the_margin_are_a_short_day_that_needs_review():
    # Mo, 29 Nov 2026 9:12:43 (answer 3): alert for a day shorter than the shift by more than 2 hours. No calculation change.
    p = one([t(8), t(9, 30)])
    assert (p["status"], p["issues"], p["worked_minutes"]) == ("needs_review", ["short_day_over_two_hours"], 90)


def test_two_punches_before_the_shift_start_are_a_short_day_that_needs_review():
    p = one([t(6, 30), t(7)])
    assert (p["status"], p["issues"], p["worked_minutes"]) == ("needs_review", ["short_day_over_two_hours"], 30)


def test_two_normal_punches_give_the_full_shift():
    assert one([t(8), t(16)])["worked_minutes"] == 480


@pytest.mark.parametrize("punches,status,issues", [
    ([t(8), t(12), t(16)], "needs_review", ["odd_fingerprint_punch_count"]),
    ([t(8), t(12), t(13), t(16)], "ready_for_review", []),
    ([t(8), t(10), t(12), t(14), t(16)], "needs_review", ["odd_fingerprint_punch_count"]),
])
def test_three_four_five_punches_use_first_and_last_and_only_the_odd_counts_are_flagged(punches, status, issues):
    # The middle punches are still ignored in the calculation (no change); an odd count is only an HR alert.
    p = one(punches)
    assert (p["first_clock_in"], p["last_clock_out"], p["worked_minutes"], p["status"], p["issues"]) == (t(8), t(16), 480, status, issues)


def test_exact_duplicate_punch_time_is_flagged():
    p = one([t(8), t(8), t(16)])
    assert p["status"] == "needs_review" and p["issues"] == ["duplicate_fingerprint_events"] and p["worked_minutes"] == 480


def test_the_input_order_does_not_change_the_result():
    assert one([t(16), t(8), t(12)]) == one([t(8), t(12), t(16)])


def test_day_function_sorts_unsorted_punches_itself():
    from app.attendance_reconciliation import reconcile_attendance_day
    pattern = wide(91, "08:00", "16:00")
    shuffled = reconcile_attendance_day(work_date=DAY, shift_pattern=pattern, program_clock_in=None, program_clock_out=None,
                                        fingerprint_punches=[t(16), t(8), t(12)])
    assert (shuffled["first_clock_in"], shuffled["last_clock_out"]) == (t(8), t(16))

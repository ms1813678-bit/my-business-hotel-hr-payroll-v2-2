from datetime import datetime
from tests.test_attendance_reconcile_unit import MORNING, build, pat


# ---- reviewer 2 gaps (delta v4): the matched shift window's START edge, for a shift that starts just after midnight ----
EARLY = pat(71, "01:00", "09:00")


def _early_shift_with_stray_the_evening_before(stray):
    # Nov 3: 07:01 matches MORNING (08:00). Nov 4: 01:59 matches EARLY (01:00-09:00), out 10:59. The Nov 3 evening punch
    # `stray` is either inside EARLY's evidence window (from 23:00 on Nov 3) or outside it.
    punches = [datetime(2026, 11, 3, 7, 1), stray, datetime(2026, 11, 4, 1, 59), datetime(2026, 11, 4, 10, 59)]
    rows = build([{"employee_id": 1, "punch_at": p} for p in punches], [EARLY, MORNING])
    return {k.day: (v["status"], tuple(v["issues"])) for k, v in rows.items()}


def test_a_punch_exactly_120_minutes_before_the_next_matched_shift_belongs_to_it_and_makes_no_phantom_row():
    assert sorted(_early_shift_with_stray_the_evening_before(datetime(2026, 11, 3, 23, 0))) == [3, 4]


def test_a_punch_one_minute_earlier_than_that_window_stays_visible_as_a_review_row():
    rows = _early_shift_with_stray_the_evening_before(datetime(2026, 11, 3, 22, 59))
    assert sorted(rows) == [2, 3, 4] and rows[2] == ("needs_review", ("fingerprint_shift_unmatched_or_ambiguous",))


def test_a_punch_one_minute_inside_the_window_makes_no_phantom_row():
    assert sorted(_early_shift_with_stray_the_evening_before(datetime(2026, 11, 3, 23, 1))) == [3, 4]

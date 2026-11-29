"""Direct unit pins for app/attendance_reconciliation.py found by a mutation sweep (29 Nov 2026): shift_window input
checks and a 24-hour shift, the program-report endpoints with fingerprint evidence, and the program-only overnight fix.
Synthetic data, no database, no product change."""
from datetime import date, datetime, time, timedelta

import pytest

from app.attendance_reconciliation import reconcile_attendance_day, shift_window
from tests.test_attendance_calendar_edges import pat

DAY = date(2026, 11, 10)
MORNING = pat(91, "08:00", "16:00")
NIGHT = pat(21, "23:00", "07:00")


def t(h, m=0, d=10):
    return datetime(2026, 11, d, h, m)


def day(pattern, program_in=None, program_out=None, punches=()):
    return reconcile_attendance_day(work_date=DAY, shift_pattern=pattern, program_clock_in=program_in,
                                    program_clock_out=program_out, fingerprint_punches=list(punches))


@pytest.mark.parametrize("bad", [{"start_time": None, "end_time": time(16)}, {"start_time": time(8), "end_time": None},
                                 {"start_time": "08:00", "end_time": time(16)}, {"start_time": time(8), "end_time": "16:00"}, {}])
def test_shift_window_needs_two_real_times(bad):
    with pytest.raises(ValueError, match="shift_pattern_requires_start_and_end_times"):
        shift_window(DAY, bad)


def test_equal_start_and_end_is_a_24_hour_window_not_zero():
    start, end = shift_window(DAY, {"start_time": time(8), "end_time": time(8)})
    assert end - start == timedelta(hours=24)


def test_overnight_window_ends_the_next_day():
    start, end = shift_window(DAY, NIGHT)
    assert (start, end) == (t(23), t(7, d=11))


def test_one_punch_with_only_a_program_clock_in_is_still_flagged_as_one_punch():
    p = day(MORNING, program_in=t(8), punches=[t(8, 1)])
    assert "only_one_fingerprint_event" in p["issues"]


def test_one_punch_with_both_program_endpoints_is_not_flagged_as_one_punch():
    p = day(MORNING, program_in=t(8), program_out=t(16), punches=[t(8, 1)])
    assert "only_one_fingerprint_event" not in p["issues"] and p["worked_minutes"] == 480


def test_no_punch_with_only_a_program_clock_in_is_flagged_missing_evidence():
    p = day(MORNING, program_in=t(8))
    assert "missing_fingerprint_evidence" in p["issues"] and "incomplete_attendance_endpoints" in p["issues"]


def test_no_punch_with_both_program_endpoints_is_clean_and_computed_from_the_program():
    p = day(MORNING, program_in=t(8), program_out=t(16))
    assert p["issues"] == [] and p["worked_minutes"] == 480


def test_program_overnight_out_written_on_the_start_date_moves_to_the_next_day():
    # program report: in 23:00 and out "07:00" both dated the start day: the out is after the in on the next day
    p = day(NIGHT, program_in=t(23), program_out=t(7))
    assert p["worked_minutes"] == 480 and p["selected_clock_out"] == t(7, d=11) and p["issues"] == []


def test_the_same_reversed_times_on_a_day_shift_are_an_error_not_a_fix():
    p = day(MORNING, program_in=t(16), program_out=t(8))
    assert "clock_out_not_after_clock_in" in p["issues"] and p["worked_minutes"] is None


def test_overnight_fix_only_applies_to_an_out_dated_on_the_work_date():
    p = day(NIGHT, program_in=t(23), program_out=t(7, d=9))
    assert "clock_out_not_after_clock_in" in p["issues"] and p["worked_minutes"] is None


# ---- survivors of the second sweep batch ----
from app.attendance_reconciliation import build_monthly_reconciliation_proposals, resolve_security_shift  # noqa: E402

SEC = pat(41, "07:00", "19:00")


@pytest.mark.parametrize("assignment,reason", [
    (None, "security_roster_assignment_missing"),
    ({"employee_id": 2, "work_date": DAY, "shift_pattern_id": 41}, "security_roster_assignment_identity_mismatch"),
    ({"employee_id": 1, "work_date": DAY + timedelta(days=1), "shift_pattern_id": 41}, "security_roster_assignment_identity_mismatch"),
    ({"employee_id": 2, "work_date": DAY + timedelta(days=1), "shift_pattern_id": 41}, "security_roster_assignment_identity_mismatch"),
    ({"employee_id": 1, "work_date": DAY, "shift_pattern_id": 99}, "security_roster_shift_pattern_missing_or_ambiguous"),
    ({"employee_id": 1, "work_date": DAY, "shift_pattern_id": None}, "security_roster_shift_pattern_missing_or_ambiguous"),
])
def test_security_roster_refusals_name_their_reason_and_never_pick_a_shift(assignment, reason):
    result = resolve_security_shift(1, DAY, assignment, [SEC])
    assert result["status"] == "needs_review" and result["shift"] is None and result["reason"] == reason


def test_security_roster_duplicate_pattern_ids_are_ambiguous():
    result = resolve_security_shift(1, DAY, {"employee_id": 1, "work_date": DAY, "shift_pattern_id": 41}, [SEC, dict(SEC)])
    assert result["reason"] == "security_roster_shift_pattern_missing_or_ambiguous"


def test_security_roster_exact_match_gives_the_pattern():
    result = resolve_security_shift(1, DAY, {"employee_id": 1, "work_date": DAY, "shift_pattern_id": 41}, [SEC])
    assert result["status"] == "ready_for_review" and result["shift"] is SEC and result["reason"] is None


def build(punches, patterns, program_events=(), start=date(2026, 11, 1), end=date(2026, 11, 12)):
    return {i["proposal"]["work_date"]: i["proposal"] for i in build_monthly_reconciliation_proposals(
        employees=[{"id": 1, "department_id": 2}], period_start=start, period_end=end, program_events=list(program_events),
        fingerprint_events=punches, patterns_by_department={2: patterns}, security_assignments=[], security_department_id=99,
        security_approved_dates=set())}


def test_events_without_a_real_time_or_without_an_employee_are_ignored_not_crashing():
    good = {"employee_id": 1, "punch_at": t(8)}
    junk = [{"employee_id": 1, "punch_at": "2026-11-10 08:00"}, {"employee_id": None, "punch_at": t(9)},
            {"employee_id": 1, "punch_at": None}, {"punch_at": t(10)}]
    assert build([good] + junk + [{"employee_id": 1, "punch_at": t(16)}], [MORNING]).keys() == {DAY}
    program_junk = [{"employee_id": 1, "punch_at": "x", "event_type": "in"}, {"employee_id": None, "punch_at": t(8), "event_type": "in"}]
    assert build([good, {"employee_id": 1, "punch_at": t(16)}], [MORNING], program_events=program_junk)[DAY]["program_clock_in"] is None


LATE = pat(51, "09:00", "17:00")


def _night_then_next_morning(second_punch):
    return build([{"employee_id": 1, "punch_at": p} for p in (datetime(2026, 11, 4, 23, 2), second_punch)], [NIGHT, LATE])


def test_the_previous_night_shift_evidence_window_ends_exactly_120_minutes_after_its_end():
    # NIGHT ends 07:00 on Nov 5; the window runs to 09:00 inclusive.
    assert list(_night_then_next_morning(datetime(2026, 11, 5, 9, 0))) == [date(2026, 11, 4)]


def test_one_minute_after_that_window_the_punch_opens_a_new_matched_day():
    rows = _night_then_next_morning(datetime(2026, 11, 5, 9, 1))
    assert sorted(rows) == [date(2026, 11, 4), date(2026, 11, 5)]


def _program(kind, at):
    return {"employee_id": 1, "punch_at": at, "event_type": kind}


@pytest.mark.parametrize("in_kind,out_kind", [("in", "out"), ("IN", "OUT"), ("Clock In", "Clock Out"), ("check in", "check out")])
def test_program_events_are_read_by_type_in_any_case(in_kind, out_kind):
    fingerprints = [{"employee_id": 1, "punch_at": t(8)}, {"employee_id": 1, "punch_at": t(16)}]
    rows = build(fingerprints, [MORNING], program_events=[_program(in_kind, t(8)), _program(out_kind, t(16))])
    assert rows[DAY]["program_clock_in"] == t(8) and rows[DAY]["program_clock_out"] == t(16)
    assert rows[DAY]["worked_minutes"] == 480 and rows[DAY]["issues"] == []


def test_a_day_with_only_program_events_has_no_shift_so_it_gets_no_hours_current_behavior():
    # CURRENT: the shift is only ever inferred from the first fingerprint punch. A program-only day keeps the program
    # endpoints for HR but is needs_review with no worked minutes (nothing is manufactured).
    rows = build([], [MORNING], program_events=[_program("in", t(8)), _program("out", t(16))])
    assert rows[DAY]["status"] == "needs_review" and rows[DAY]["issues"] == ["fingerprint_shift_inference_missing"]
    assert rows[DAY]["worked_minutes"] is None and rows[DAY]["program_clock_in"] == t(8)


def test_program_events_of_another_type_are_not_endpoints():
    rows = build([], [MORNING], program_events=[_program("break", t(8)), _program("lunch", t(16))])
    assert all(r["program_clock_in"] is None and r["program_clock_out"] is None for r in rows.values())
    rows = build([{"employee_id": 1, "punch_at": t(8)}, {"employee_id": 1, "punch_at": t(16)}], [MORNING],
                 program_events=[_program("break", t(8, 5)), _program("lunch", t(15))])
    assert rows[DAY]["program_clock_in"] is None and rows[DAY]["program_clock_out"] is None and rows[DAY]["issues"] == []


def test_earliest_program_in_and_latest_program_out_win():
    rows = build([{"employee_id": 1, "punch_at": t(8)}, {"employee_id": 1, "punch_at": t(16)}], [MORNING],
                 program_events=[_program("in", t(9)), _program("in", t(8)), _program("out", t(15)), _program("out", t(16))])
    assert (rows[DAY]["program_clock_in"], rows[DAY]["program_clock_out"]) == (t(8), t(16))


def test_two_calendar_days_proposing_different_shifts_for_one_work_date_is_a_conflict_not_a_pick():
    # Nov 4 23:50 matches the 00:00 shift of Nov 5 (work date Nov 5); Nov 5 08:01 matches the 08:00 shift of Nov 5.
    patterns = [pat(31, "00:00", "08:00"), MORNING]
    rows = build([{"employee_id": 1, "punch_at": p} for p in (datetime(2026, 11, 4, 23, 50), datetime(2026, 11, 5, 8, 1))], patterns)
    assert rows[date(2026, 11, 5)]["issues"] == ["conflicting_first_punch_shift_proposals"]
    assert rows[date(2026, 11, 5)]["status"] == "needs_review" and rows[date(2026, 11, 5)]["worked_minutes"] is None


def _stray(period_start, period_end, at=datetime(2026, 11, 5, 3, 0)):
    rows = build([{"employee_id": 1, "punch_at": at}], [MORNING], start=period_start, end=period_end)
    return {k.day: (v["status"], tuple(v["issues"]), v["worked_minutes"]) for k, v in rows.items()}


REVIEW = ("needs_review", ("fingerprint_shift_unmatched_or_ambiguous",), None)


def test_an_unmatched_punch_makes_a_review_row_for_the_day_it_is_on_and_the_day_before_current_behavior():
    # CURRENT: the punch could start a shift on Nov 5 or end one that started Nov 4, so both days get a review row.
    assert _stray(date(2026, 11, 1), date(2026, 11, 8)) == {4: REVIEW, 5: REVIEW}


def test_the_unmatched_punch_rows_stay_inside_the_period():
    assert _stray(date(2026, 11, 5), date(2026, 11, 8)) == {5: REVIEW}
    assert _stray(date(2026, 11, 1), date(2026, 11, 4)) == {4: REVIEW}
    assert _stray(date(2026, 11, 6), date(2026, 11, 8)) == {}


def test_an_unmatched_punch_does_not_create_rows_two_days_away():
    assert set(_stray(date(2026, 11, 1), date(2026, 11, 8))) == {4, 5}
    assert 3 not in _stray(date(2026, 11, 1), date(2026, 11, 8)) and 6 not in _stray(date(2026, 11, 1), date(2026, 11, 8))


def _night_with_program_out(at):
    rows = build([{"employee_id": 1, "punch_at": datetime(2026, 11, 4, 23, 2)}, {"employee_id": 1, "punch_at": datetime(2026, 11, 5, 7, 2)}],
                 [NIGHT], program_events=[_program("out", at)])
    return sorted(k.day for k in rows)


@pytest.mark.parametrize("at,expected", [
    (datetime(2026, 11, 5, 7, 3), [4]),
    (datetime(2026, 11, 5, 8, 45), [4]),     # inside the 120 minute window after the shift end (outside 90)
    (datetime(2026, 11, 5, 9, 0), [4]),      # exactly the window end
    (datetime(2026, 11, 5, 9, 1), [4, 5]),   # one minute later it is a program event of its own day
])
def test_a_program_out_after_a_night_shift_belongs_to_the_previous_day_inside_the_window(at, expected):
    assert _night_with_program_out(at) == expected


@pytest.mark.parametrize("out_at,kept", [(t(18, 0), True), (t(18, 1), False)])
def test_the_evidence_window_ends_exactly_120_minutes_after_the_shift_end(out_at, kept):
    rows = build([{"employee_id": 1, "punch_at": t(8)}, {"employee_id": 1, "punch_at": t(16)}], [MORNING],
                 program_events=[_program("in", t(8)), _program("out", out_at)])
    assert (rows[DAY]["program_clock_out"] == out_at) is kept


@pytest.mark.parametrize("in_at,kept", [(t(6, 0), True), (t(5, 59), False)])
def test_the_evidence_window_starts_exactly_120_minutes_before_the_shift_start(in_at, kept):
    rows = build([{"employee_id": 1, "punch_at": t(8)}, {"employee_id": 1, "punch_at": t(16)}], [MORNING],
                 program_events=[_program("in", in_at), _program("out", t(16))])
    assert (rows[DAY]["program_clock_in"] == in_at) is kept


@pytest.mark.parametrize("last,kept", [(t(18, 0), True), (t(18, 1), False)])
def test_fingerprint_window_end_is_inclusive_at_exactly_120_minutes(last, kept):
    p = day(MORNING, punches=[t(8), last])
    assert (p["last_clock_out"] == last) is kept


def test_a_day_shift_does_not_take_next_calendar_day_punches_even_inside_its_window():
    # shift 20:00-23:30 has a window to 01:30; a 00:30 punch of the NEXT calendar day is not part of this day's row.
    late = pat(61, "20:00", "23:30")
    rows = build([{"employee_id": 1, "punch_at": p} for p in (t(20), t(23, 30), t(0, 30, d=11))], [late])
    assert rows[DAY]["last_clock_out"] == t(23, 30) and rows[DAY]["worked_minutes"] == 210


# ---- reviewer 2 findings: reconcile_attendance_day edges ----
@pytest.mark.parametrize("first,kept", [(t(6, 0), True), (t(5, 59), False), (t(6, 1), True)])
def test_fingerprint_window_start_is_inclusive_at_exactly_120_minutes_before_the_shift(first, kept):
    p = day(MORNING, punches=[first, t(16)])
    assert (p["first_clock_in"] == first) is kept


def test_fingerprint_window_start_is_120_not_119_minutes():
    assert day(MORNING, punches=[t(6, 0), t(16)])["first_clock_in"] == t(6, 0)
    assert day(MORNING, punches=[t(6, 0), t(16)])["worked_minutes"] == 600


def test_last_clock_out_needs_two_punches_inside_the_window():
    one = day(MORNING, punches=[t(8)])
    assert one["last_clock_out"] is None and one["first_clock_in"] == t(8)
    two = day(MORNING, punches=[t(8), t(16)])
    assert two["last_clock_out"] == t(16)


def test_program_in_that_differs_from_the_first_fingerprint_is_flagged_in_both_directions():
    earlier = day(MORNING, program_in=t(7, 50), punches=[t(8), t(16)])
    later = day(MORNING, program_in=t(8, 10), punches=[t(8), t(16)])
    same = day(MORNING, program_in=t(8), punches=[t(8), t(16)])
    assert "program_fingerprint_clock_in_mismatch" in earlier["issues"] and "program_fingerprint_clock_in_mismatch" in later["issues"]
    assert "program_fingerprint_clock_in_mismatch" not in same["issues"]


def test_program_out_that_differs_from_the_last_fingerprint_is_flagged_in_both_directions():
    earlier = day(MORNING, program_out=t(15, 50), punches=[t(8), t(16)])
    later = day(MORNING, program_out=t(16, 10), punches=[t(8), t(16)])
    same = day(MORNING, program_out=t(16), punches=[t(8), t(16)])
    assert "program_fingerprint_clock_out_mismatch" in earlier["issues"] and "program_fingerprint_clock_out_mismatch" in later["issues"]
    assert "program_fingerprint_clock_out_mismatch" not in same["issues"]


def test_a_single_issue_is_enough_for_needs_review_and_none_means_ready():
    one_issue = day(MORNING, program_in=t(8, 10), punches=[t(8), t(16)])
    assert len(one_issue["issues"]) == 1 and one_issue["status"] == "needs_review"
    assert day(MORNING, punches=[t(8), t(16)])["status"] == "ready_for_review"


def test_program_values_win_for_the_selected_endpoints_and_the_fingerprint_stays_visible():
    p = day(MORNING, program_in=t(8, 10), program_out=t(15, 50), punches=[t(8), t(16)])
    assert (p["selected_clock_in"], p["selected_clock_out"]) == (t(8, 10), t(15, 50))
    assert (p["first_clock_in"], p["last_clock_out"]) == (t(8), t(16)) and p["worked_minutes"] == 460


# ---- reviewer 2 survivors S9 and S10 ----
def test_equal_in_and_out_on_a_day_shift_is_bad_data_not_just_incomplete():
    p = day(MORNING, program_in=t(8), program_out=t(8))
    assert "clock_out_not_after_clock_in" in p["issues"] and p["worked_minutes"] is None and p["status"] == "needs_review"


def test_overnight_out_dated_after_the_work_date_and_not_after_the_in_is_flagged_not_shifted_a_second_day():
    # in is on the day after the work date, out is earlier on that same later date: bad data. Only an out dated ON the
    # work date is moved to the next day.
    p = day(NIGHT, program_in=t(23, d=11), program_out=t(7, d=11))
    assert "clock_out_not_after_clock_in" in p["issues"] and p["worked_minutes"] is None
    assert p["selected_clock_out"] == t(7, d=11)

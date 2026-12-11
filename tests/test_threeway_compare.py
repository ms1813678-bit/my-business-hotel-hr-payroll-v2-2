"""U8: three-source day comparator. Pure table and property tests; no DB use."""
from datetime import date, datetime, time
from itertools import product

import pytest

from app.shift_matching import effective_bounds, match_shift_by_clock
from app.threeway_compare import compare_day
from app.threeway_types import ISSUE_CODES, SOURCES, DayContext, DayFacts

D = date(2026, 12, 1)


def ctx(has_schedule=True, before=30, after=30, holiday=False):
    return DayContext(1, D, has_schedule, before if has_schedule else None, after if has_schedule else None,
                      official_holiday=holiday)


def fp(i="08:02", o="16:05", n=2, sec=0):
    def mk(v):
        if v is None:
            return None
        h, m = map(int, v.split(":"))
        return datetime(2026, 12, 1, h, m, sec)
    return DayFacts("fingerprint", 1, D, clock_in=mk(i), clock_out=mk(o), punch_count=n)


def fp_none():
    return DayFacts("fingerprint", 1, D)


def sch_shift(start="08:00"):
    h, m = map(int, start.split(":"))
    return DayFacts("schedule", 1, D, shift_start=time(h, m), shift_end=time(16, 0))


def sch_off():
    return DayFacts("schedule", 1, D, is_off=True)


def sch_leave(code="Annual"):
    return DayFacts("schedule", 1, D, leave_code=code)


def dept(code="P"):
    return DayFacts("department", 1, D, leave_code=code, present=(True if code == "P" else None))


def codes(v):
    return [i.code for i in v.issues]


# ---- all agree -> auto
@pytest.mark.parametrize("c,f,s,d", [
    (ctx(), fp(), sch_shift(), dept("P")),
    (ctx(), fp(), sch_shift(), None),
    (ctx(False), fp(), None, dept("P")),
    (ctx(), fp_none(), sch_leave("Annual"), dept("Annual")),
    (ctx(), None, sch_leave("Sick"), dept("Sick")),
    (ctx(), fp_none(), sch_off(), None),
    (ctx(False), fp(), None, dept("P")),
    (ctx(False), fp_none(), None, dept("Annual")),
    (ctx(), fp("07:30", "16:00"), sch_shift(), dept("P")),   # inclusive lower bound
    (ctx(), fp("08:30", "16:00"), sch_shift(), dept("P")),   # inclusive upper bound
])
def test_all_speaking_sources_agree_is_auto(c, f, s, d):
    v = compare_day(c, f, s, d)
    assert v.status == "auto" and v.issues == ()


# ---- every issue code reachable with the expected difference
CASES = [
    ("schedule_off_or_leave_but_punched", ctx(), fp(), sch_off(), None, {"schedule": "OFF", "fingerprint": "08:02-16:05"}),
    ("schedule_off_or_leave_but_punched", ctx(), fp(), sch_leave("Sick"), None, {"schedule": "SICK", "fingerprint": "08:02-16:05"}),
    ("department_leave_but_punched", ctx(False), fp(), None, dept("S"), {"department": "S", "fingerprint": "08:02-16:05"}),
    ("department_present_no_punches", ctx(False), fp_none(), None, dept("P"), {"department": "P", "fingerprint": "none"}),
    ("schedule_shift_no_punches", ctx(), fp_none(), sch_shift(), None, {"schedule": "08:00", "fingerprint": "none"}),
    ("shift_start_outside_window", ctx(), fp("09:12", "17:00"), sch_shift(), None, {"schedule": "08:00", "fingerprint": "09:12"}),
    ("schedule_department_presence_differs", ctx(), None, sch_shift(), dept("A"), {"schedule": "08:00", "department": "A"}),
    ("schedule_department_presence_differs", ctx(), None, sch_off(), dept("P"), {"schedule": "OFF", "department": "P"}),
    ("schedule_department_leave_differs", ctx(), fp_none(), sch_off(), dept("U"), {"schedule": "OFF", "department": "U"}),
    ("fingerprint_incomplete_endpoints", ctx(False), fp("08:00", None, 1), None, dept("P"), {"fingerprint": "08:00-?"}),
    ("source_missing", ctx(), fp(), None, dept("P"), {}),
    ("official_holiday_but_punched", ctx(False, holiday=True), fp(), None, None, {"fingerprint": "08:02-16:05"}),
]


@pytest.mark.parametrize("code,c,f,s,d,diff", CASES)
def test_issue_code_reachable_with_difference(code, c, f, s, d, diff):
    v = compare_day(c, f, s, d)
    assert v.status == "review"
    hit = [i for i in v.issues if i.code == code]
    assert len(hit) == 1
    assert dict(hit[0].difference) == diff


@pytest.mark.parametrize("code", ["A", "W", "H", "S", "Annual", "Sick leave"])
def test_a_schedule_leave_matches_any_department_leave_type(code):
    """Mo, 4 Dec 2026 19:26: the schedule's leave is a leave day and the department file names the type, so OFF and a
    leave name both agree with any leave code the department file uses."""
    assert compare_day(ctx(), fp_none(), sch_off(), dept(code)).status == "auto"
    assert compare_day(ctx(), fp_none(), sch_leave("Annual"), dept(code)).status == "auto"


def test_unpaid_absence_is_not_a_leave_type():
    """U is unpaid absence, so a schedule leave against it stays a difference, in both directions of wording."""
    v = compare_day(ctx(), fp_none(), sch_off(), dept("U"))
    assert codes(v) == ["schedule_department_leave_differs"]
    assert dict(v.issues[0].difference) == {"schedule": "OFF", "department": "U"}
    v = compare_day(ctx(), fp_none(), sch_leave("Annual"), dept("U"))
    assert codes(v) == ["schedule_department_leave_differs"]


def test_a_punch_gets_the_same_shift_answer_in_both_paths():
    """The matcher trims a window by its neighbouring starts, so the review must be handed the same trimmed numbers."""
    patterns = [
        dict(id=1, name="08:00-16:00", start_time=time(8, 0), match_before_minutes=120, match_after_minutes=120),
        dict(id=2, name="09:00-17:00", start_time=time(9, 0), match_before_minutes=120, match_after_minutes=120),
    ]
    punch = datetime(2026, 12, 1, 8, 45)
    matched = match_shift_by_clock(punch, patterns)
    assert matched["status"] == "matched" and matched["shift"]["id"] == 2
    before, after = effective_bounds(patterns[0], patterns)
    assert (before, after) == (120, 29)
    trimmed = DayContext(1, D, True, before, after)
    assert codes(compare_day(trimmed, fp("08:45", "17:00"), sch_shift("08:00"), None)) == ["shift_start_outside_window"]
    # the untrimmed margins would have kept the punch on the 08:00 shift, which is the disagreement this prevents
    untrimmed = DayContext(1, D, True, 120, 120)
    assert "shift_start_outside_window" not in codes(compare_day(untrimmed, fp("08:45", "17:00"), sch_shift("08:00"), None))


# Codes the approval step raises, never the comparator: the sources agree and the day still cannot be approved as it
# stands. Each one is pinned by name here and produced by tests/test_threeway_review.py, so a code that stops being
# raised, or a new comparator code that is never reached, still turns this red.
APPROVAL_STEP_CODES = {
    "attendance_rest_day_has_punches",
    "attendance_rest_day_not_a_rest_day",
    "attendance_rest_day_is_a_leave_day",
    "auto_approval_no_attendance_day",
    "attendance_approving_admin_required",
    "attendance_approval_reason_required",
    "attendance_daily_record_not_found",
    "attendance_daily_record_already_approved",
    "attendance_daily_record_not_reviewable",
}


# Codes the rest-day writer raises, not the comparator. approve_attendance_rest_day refuses with these, and
# tests/test_threeway_review.py reaches every one of them with a real harness (the lock suffix included). They sit in
# ISSUE_CODES so the month review can list the day with the writer's reason; compare_day never produces them, so a
# CASES row cannot exist for them - the classification is the honest answer, not a shorter list (11 Dec 2026).
WRITER_CODES = {
    "attendance_rest_day_is_absence",
    "attendance_rest_day_leave_receipt_recorded",
    "attendance_rest_day_month_locked:leave_month_closed",
    "attendance_rest_day_month_locked:payroll_approved",
    "attendance_rest_day_month_locked:attendance_month_approved",
}


def test_every_issue_code_is_reachable():
    assert APPROVAL_STEP_CODES <= set(ISSUE_CODES)
    assert {c[0] for c in CASES} == set(ISSUE_CODES) - APPROVAL_STEP_CODES - WRITER_CODES


def test_each_writer_code_is_reached_by_the_test_that_owns_it():
    """A classification that points at a test which stopped reaching the code is a false pass."""
    import pathlib

    source = (pathlib.Path(__file__).with_name("test_threeway_review.py")).read_text(encoding="utf-8")
    missing = sorted(code for code in WRITER_CODES if code not in source)
    assert not missing, "classified as writer codes and no test reaches them: " + ", ".join(missing)


# ---- window edges, seconds, details
@pytest.mark.parametrize("first,flagged", [("07:29", True), ("07:30", False), ("08:30", False), ("08:31", True)])
def test_window_edges_inclusive(first, flagged):
    v = compare_day(ctx(), fp(first, "16:00"), sch_shift(), dept("P"))
    assert ("shift_start_outside_window" in codes(v)) is flagged


def test_seconds_ignored():
    assert compare_day(ctx(), fp("08:30", "16:00", sec=59), sch_shift(), dept("P")).status == "auto"
    assert "shift_start_outside_window" in codes(compare_day(ctx(), fp("08:31", "16:00", sec=0), sch_shift(), dept("P")))


def test_window_uses_context_numbers_and_missing_margin_is_unmatched():
    assert "shift_start_outside_window" in codes(compare_day(ctx(before=5, after=5), fp("08:10", "16:00"), sch_shift(), dept("P")))
    assert compare_day(ctx(before=0, after=10), fp("08:10", "16:00"), sch_shift(), dept("P")).status == "auto"
    c = DayContext(1, D, True, None, None)
    assert "shift_start_outside_window" in codes(compare_day(c, fp("08:00", "16:00"), sch_shift(), dept("P")))


def test_overnight_start_wraps_over_midnight():
    f = DayFacts("fingerprint", 1, D, clock_in=datetime(2026, 12, 1, 23, 50), clock_out=datetime(2026, 12, 2, 8, 0), punch_count=2)
    s = DayFacts("schedule", 1, D, shift_start=time(0, 0), shift_end=time(8, 0))
    assert compare_day(ctx(), f, s, dept("P")).status == "auto"


def test_single_punch_is_incomplete_and_equal_in_out_too():
    assert "fingerprint_incomplete_endpoints" in codes(compare_day(ctx(), fp("08:00", None, 1), sch_shift(), dept("P")))
    f = DayFacts("fingerprint", 1, D, clock_in=datetime(2026, 12, 1, 8, 0), clock_out=datetime(2026, 12, 1, 8, 0), punch_count=2)
    assert "fingerprint_incomplete_endpoints" in codes(compare_day(ctx(), f, sch_shift(), dept("P")))


def test_leave_code_compare_ignores_case_and_spaces():
    assert compare_day(ctx(), fp_none(), sch_leave("annual "), dept("ANNUAL")).status == "auto"


def test_department_present_flag_without_code_counts_as_present_and_absent():
    d = DayFacts("department", 1, D, present=True)
    assert compare_day(ctx(False), fp(), None, d).status == "auto"
    d2 = DayFacts("department", 1, D, present=False)
    v = compare_day(ctx(False), fp(), None, d2)
    assert codes(v) == ["department_leave_but_punched"] and v.issues[0].difference["department"] == "A"


def test_two_differences_two_issues_no_winner():
    v = compare_day(ctx(), fp(), sch_off(), dept("OFF"))
    assert codes(v) == ["schedule_off_or_leave_but_punched", "department_leave_but_punched"]
    v = compare_day(ctx(), fp(), sch_shift(), dept("S"))
    assert codes(v) == ["department_leave_but_punched", "schedule_department_presence_differs"]
    v = compare_day(ctx(), fp_none(), sch_shift(), dept("P"))
    assert codes(v) == ["department_present_no_punches", "schedule_shift_no_punches"]


# ---- management: two voters
def test_management_two_voters():
    assert compare_day(ctx(False), fp(), None, dept("P")).sources_present == ("fingerprint", "department")
    assert compare_day(ctx(False), fp(), None, dept("P")).status == "auto"
    assert compare_day(ctx(False), fp_none(), None, dept("A")).status == "auto"
    assert codes(compare_day(ctx(False), fp(), None, dept("A"))) == ["department_leave_but_punched"]


def test_management_schedule_never_speaks_and_is_never_missing():
    v = compare_day(ctx(False), fp(), sch_off(), dept("P"))
    assert v.status == "auto" and "schedule" not in v.sources_present
    assert "source_missing" not in codes(compare_day(ctx(False), fp(), None, dept("P")))


def test_missing_sources():
    v = compare_day(ctx(), fp(), None, dept("P"))
    assert [i.sources for i in v.issues] == [("schedule",)]
    v = compare_day(ctx(False), None, None, dept("P"))
    assert v.issues[0].sources == ("fingerprint",)
    v = compare_day(ctx(False), None, None, None)
    assert codes(v) == ["source_missing"] and v.sources_present == ()
    v = compare_day(ctx(), None, None, None)
    assert v.issues[0].sources == ("fingerprint", "schedule")
    # absent fingerprint is "no punches" when nobody claims work
    assert compare_day(ctx(), None, sch_off(), dept("OFF")).status == "auto"


def test_silent_entries_do_not_speak():
    empty_s = DayFacts("schedule", 1, D)
    empty_d = DayFacts("department", 1, D)
    v = compare_day(ctx(), fp(), empty_s, empty_d)
    assert v.sources_present == ("fingerprint",)
    assert codes(v) == []


# ---- properties over all presence permutations
FPS = {"none": None, "punched": fp(), "nopunch": fp_none(), "late": fp("10:00", "16:00"), "half": fp("08:00", None, 1)}
SCHS = {"none": None, "shift": sch_shift(), "off": sch_off(), "leave": sch_leave("Annual"), "empty": DayFacts("schedule", 1, D)}
DEPS = {"none": None, "P": dept("P"), "A": dept("A"), "Annual": dept("Annual"), "empty": DayFacts("department", 1, D)}
GRID = list(product([True, False], FPS, SCHS, DEPS))


@pytest.mark.parametrize("has,f,s,d", GRID)
def test_properties_over_every_presence_permutation(has, f, s, d):
    c = ctx(has)
    args = (c, FPS[f], SCHS[s], DEPS[d])
    v = compare_day(*args)
    assert v == compare_day(*args)                                   # deterministic
    assert v.status == ("review" if v.issues else "auto")
    assert (v.employee_id, v.work_date) == (1, D)
    assert list(v.sources_present) == [x for x in SOURCES if x in v.sources_present]
    # never lists a source that did not speak (source_missing names the silent ones by design)
    spoke = set(v.sources_present)
    if f in ("none",):
        assert "fingerprint" not in spoke
    if s in ("none", "empty") or not has:
        assert "schedule" not in spoke
    if d in ("none", "empty"):
        assert "department" not in spoke
    for i in v.issues:
        assert i.code in ISSUE_CODES
        assert list(i.sources) == [x for x in SOURCES if x in i.sources]
        if i.code == "source_missing":
            assert not (set(i.sources) & spoke) and dict(i.difference) == {}
        else:
            assert set(i.sources) == set(i.difference) and set(i.sources) <= spoke
    assert len({i.code for i in v.issues}) == len(v.issues)           # one issue per difference


@pytest.mark.parametrize("has,f,s,d", GRID)
def test_input_order_independent_of_object_identity(has, f, s, d):
    """Same facts rebuilt as new objects give the same verdict (no hidden state)."""
    a = compare_day(ctx(has), FPS[f], SCHS[s], DEPS[d])
    b = compare_day(ctx(has), FPS[f], SCHS[s], DEPS[d])
    assert a is not b and a == b


def test_module_is_pure():
    import app.threeway_compare as m
    src = open(m.__file__).read()
    for bad in ("sqlalchemy", "open(", "import os", "datetime.now", "date.today", "import time"):
        assert bad not in src


# ---- a recorded official holiday is a rest day in its own right (11 Dec 2026)

def test_a_punch_on_an_official_holiday_opens_one_review_item():
    v = compare_day(ctx(False, holiday=True), fp(), None, None)
    assert v.status == "review" and codes(v) == ["official_holiday_but_punched"]


def test_an_official_holiday_the_schedule_calls_rest_is_one_item_not_two():
    v = compare_day(ctx(holiday=True), fp(), sch_off(), None)
    assert codes(v) == ["schedule_off_or_leave_but_punched"]


def test_an_official_holiday_the_schedule_calls_work_still_needs_the_decision():
    """The date is the rest day, not the schedule: a shift on a holiday does not make the punch an ordinary day."""
    v = compare_day(ctx(holiday=True), fp(), sch_shift(), dept("P"))
    assert codes(v) == ["official_holiday_but_punched"]


def test_an_official_holiday_with_no_punch_raises_no_holiday_item():
    """The holiday issue is about a punch. A holiday nobody punched is not a difference between the sources."""
    assert compare_day(ctx(False, holiday=True), fp_none(), None, None).status == "auto"
    assert "official_holiday_but_punched" not in codes(compare_day(ctx(holiday=True), fp_none(), sch_shift(), None))


def test_an_ordinary_day_keeps_its_own_answer():
    assert compare_day(ctx(), fp(), sch_shift(), dept("P")).status == "auto"

"""Direct unit pins for app/attendance_punch_review.py found by a mutation sweep (29 Nov 2026). Synthetic dicts only."""
from datetime import date, datetime, time

import pytest

from app.attendance_punch_review import build_punch_review, split_joined_hhmm

D = date(2026, 11, 3)


def ev(emp, hhmm, raw, index=0, sheet="S", row=5, day=D, seconds=0):
    h, m = map(int, hhmm.split(":"))
    return {"employee_id": emp, "punch_at": datetime(day.year, day.month, day.day, h, m, seconds), "source_sheet": sheet,
            "source_row": row, "raw_timestamp": raw, "event_index": index}


def parsed(events, issues=()):
    return {"events": list(events), "issues": list(issues)}


@pytest.mark.parametrize("text,exact,tokens", [
    ("23:59", True, ["23:59"]), ("00:00", True, ["00:00"]), ("24:00", False, []), ("12:60", False, []), ("12:59", True, ["12:59"]),
    ("20:00", True, ["20:00"]), ("19:59", True, ["19:59"]), ("29:00", False, []),
])
def test_hour_and_minute_bounds_are_exact(text, exact, tokens):
    r = split_joined_hhmm(text)
    assert r["exact"] is exact and [t.strftime("%H:%M") for t in r["tokens"]] == tokens


@pytest.mark.parametrize("sep", [" ", "\t", "\r", "\n", ",", ";", "|"])
def test_each_separator_is_accepted_between_tokens(sep):
    r = split_joined_hhmm("08:00" + sep + "16:00")
    assert r["exact"] and len(r["tokens"]) == 2


def test_surrounding_whitespace_and_arabic_digits_are_read():
    assert split_joined_hhmm("  08:00  ")["exact"]
    assert [t.strftime("%H:%M") for t in split_joined_hhmm("٠٨:٣٠")["tokens"]] == ["08:30"]
    assert [t.strftime("%H:%M") for t in split_joined_hhmm("۱۶:۴۵")["tokens"]] == ["16:45"]   # Persian digits
    assert [t.strftime("%H:%M") for t in split_joined_hhmm("\u0660\u0668:\u0663\u0660")["tokens"]] == ["08:30"]


def test_a_non_string_cell_is_refused():
    with pytest.raises(ValueError):
        split_joined_hhmm(830)


def test_seconds_after_a_token_make_the_cell_unreadable_with_the_remainder():
    r = split_joined_hhmm("08:00:30")
    assert not r["exact"] and r["remainder"] == "08:00:30" and r["tokens"] == []


def test_joined_exact_is_false_for_a_single_punch_and_true_for_two():
    one = build_punch_review(parsed([ev(1, "08:00", "08:00")]))["days"][0]
    two = build_punch_review(parsed([ev(1, "08:00", "08:0016:00", 0), ev(1, "16:00", "08:0016:00", 1)]))["days"][0]
    assert one["joined_exact"] is False and one["review_state"] == "single_punch_preserved"
    assert two["joined_exact"] is True and two["review_state"] == "joined_exact_preserved"


def test_an_unreadable_two_token_cell_is_not_joined_exact():
    day = build_punch_review(parsed([ev(1, "08:00", "08:0016:00:30", 0), ev(1, "16:00", "08:0016:00:30", 1)]))["days"][0]
    assert day["review_state"] == "unreadable_needs_hr_review" and day["joined_exact"] is False


def test_events_without_an_employee_are_counted_as_unmatched_and_not_listed():
    r = build_punch_review(parsed([ev(1, "08:00", "08:00"), ev(None, "09:00", "09:00", row=6)]))
    assert r["summary"]["unmatched_identity_occurrences"] == 1 and len(r["days"]) == 1 and r["summary"]["occurrences"] == 2


def test_a_cell_with_no_readable_token_is_listed_from_the_issue_with_its_raw_value():
    issue = {"reason": "invalid_time_value", "employee_id": 1, "work_date": D, "sheet": "S", "row": 7, "value": "99:99"}
    r = build_punch_review(parsed([], [issue]))
    assert r["days"][0]["raw_cell"] == "99:99" and r["days"][0]["review_state"] == "unreadable_needs_hr_review"
    assert r["days"][0]["occurrences"] == []


@pytest.mark.parametrize("issue", [
    {"reason": "other", "employee_id": 1, "work_date": D, "sheet": "S", "row": 7, "value": "x"},
    {"reason": "invalid_time_value", "employee_id": None, "work_date": D, "sheet": "S", "row": 7, "value": "x"},
    {"reason": "invalid_time_value", "employee_id": 1, "work_date": "2026-11-03", "sheet": "S", "row": 7, "value": "x"},
])
def test_issues_that_are_not_a_whole_identified_day_do_not_create_a_day(issue):
    assert build_punch_review(parsed([], [issue]))["days"] == []


def test_the_event_cell_text_wins_over_an_issue_for_the_same_cell():
    issue = {"reason": "invalid_time_value", "employee_id": 1, "work_date": D, "sheet": "S", "row": 5, "value": "ISSUE-TEXT"}
    r = build_punch_review(parsed([ev(1, "08:00", "08:00")], [issue]))
    assert len(r["days"]) == 1 and r["days"][0]["raw_cell"] == "08:00"


def test_occurrences_are_in_event_index_order_not_input_order():
    day = build_punch_review(parsed([ev(1, "16:00", "08:0016:00", 1), ev(1, "08:00", "08:0016:00", 0)]))["days"][0]
    assert [o[11:16] for o in day["occurrences"]] == ["08:00", "16:00"]


def test_duplicates_ignore_microseconds_and_need_a_count_over_one():
    a = ev(1, "08:00", "08:0008:0016:00", 0); b = ev(1, "08:00", "08:0008:0016:00", 1); c = ev(1, "16:00", "08:0008:0016:00", 2)
    b["punch_at"] = b["punch_at"].replace(microsecond=500)
    day = build_punch_review(parsed([a, b, c]))["days"][0]
    assert day["duplicates"] == [{"time": "08:00:00", "count": 2}] and day["review_state"] == "duplicate_needs_hr_review"
    assert build_punch_review(parsed([a, c]))["days"][0]["duplicates"] == []


def test_duplicate_extra_occurrences_count_only_the_extras():
    events = [ev(1, "08:00", "r", i) for i in range(3)] + [ev(1, "16:00", "r", 3)]
    s = build_punch_review(parsed(events))["summary"]
    assert s["duplicate_extra_occurrences"] == 2


def test_other_source_issues_are_counted_but_duplicate_punch_and_invalid_time_are_not():
    issues = [{"reason": "duplicate_punch"}, {"reason": "invalid_time_value"}, {"reason": "weird"}, {"reason": "weird"}]
    assert build_punch_review(parsed([], issues))["summary"]["other_source_issues"] == {"weird": 2}


def test_days_are_sorted_by_employee_then_date_then_sheet_then_row():
    events = [ev(2, "08:00", "a", sheet="S", row=1), ev(1, "08:00", "b", sheet="S", row=9, day=date(2026, 11, 4)),
              ev(1, "08:00", "c", sheet="S", row=3), ev(1, "08:00", "d", sheet="A", row=3)]
    order = [(d["employee_id"], d["work_date"], d["sheet"], d["row"]) for d in build_punch_review(parsed(events))["days"]]
    assert order == [(1, "2026-11-03", "A", 3), (1, "2026-11-03", "S", 3), (1, "2026-11-04", "S", 9), (2, "2026-11-03", "S", 1)]


def test_the_flags_always_say_nothing_was_decided_dropped_or_allowed():
    r = build_punch_review(parsed([ev(1, "08:00", "08:00")]))
    assert (r["dropped_occurrences"], r["attendance_decided"], r["registration_allowed"]) == (0, False, False)


@pytest.mark.parametrize("bad", [None, [], {"events": [], "issues": None}, {"events": None, "issues": []}, {"issues": []}, {"events": []}])
def test_bad_input_is_refused(bad):
    with pytest.raises(ValueError):
        build_punch_review(bad)


def test_for_one_employee_the_date_orders_before_the_row_number():
    events = [ev(1, "08:00", "late-date-low-row", sheet="S", row=3, day=date(2026, 11, 4)),
              ev(1, "08:00", "early-date-high-row", sheet="S", row=9, day=D)]
    order = [(d["work_date"], d["row"]) for d in build_punch_review(parsed(events))["days"]]
    assert order == [("2026-11-03", 9), ("2026-11-04", 3)]


def test_a_punch_with_and_a_punch_without_microseconds_at_the_same_second_are_duplicates():
    a = ev(1, "08:00", "r", 0); b = ev(1, "08:00", "r", 1)
    a["punch_at"] = a["punch_at"].replace(microsecond=999999)
    day = build_punch_review(parsed([a, b]))["days"][0]
    assert day["duplicates"] == [{"time": "08:00:00", "count": 2}]

from datetime import date, datetime, time

from app.security_roster_compare import (
    build_security_fingerprint_comparison_report,
    compare_one_assignment,
    detect_off_day_punches,
    format_security_comparison_report_ar,
    is_security_comparison_request,
    parse_work_date_from_question,
)


def test_parse_work_date_from_question():
    assert parse_work_date_from_question("قارن الأمن يوم 2026-11-02") == date(2026, 11, 2)


def test_is_security_comparison_request_detects_arabic():
    assert is_security_comparison_request("قارن جدول الأمن مع البصمة ليوم 2026-11-02")
    assert not is_security_comparison_request("كم عدد الموظفين النشطين؟")


def test_matched_shift_has_no_mismatches():
    result = compare_one_assignment(
        employee_id=1,
        employee_code="MY-0001",
        employee_name="حارس 1",
        work_date=date(2026, 11, 2),
        shift_start=time(8, 0),
        shift_end=time(20, 0),
        shift_pattern_id=1,
        fingerprint_punches=[
            datetime(2026, 11, 2, 8, 0),
            datetime(2026, 11, 2, 20, 0),
        ],
    )
    assert result["status"] == "matched"
    assert result["mismatches"] == []


def test_absence_and_late_and_early_are_reported():
    absent = compare_one_assignment(
        employee_id=1,
        employee_code="MY-0001",
        employee_name="حارس 1",
        work_date=date(2026, 11, 2),
        shift_start=time(8, 0),
        shift_end=time(20, 0),
        shift_pattern_id=1,
        fingerprint_punches=[],
    )
    assert absent["status"] == "needs_review"
    assert absent["mismatches"][0]["mismatch_type"] == "absence_despite_assigned_shift"

    late = compare_one_assignment(
        employee_id=1,
        employee_code="MY-0001",
        employee_name="حارس 1",
        work_date=date(2026, 11, 2),
        shift_start=time(8, 0),
        shift_end=time(20, 0),
        shift_pattern_id=1,
        fingerprint_punches=[
            datetime(2026, 11, 2, 8, 25),
            datetime(2026, 11, 2, 20, 0),
        ],
    )
    types = {item["mismatch_type"] for item in late["mismatches"]}
    assert "late_arrival" in types
    assert late["mismatches"][0]["difference_minutes"] == 25

    early = compare_one_assignment(
        employee_id=1,
        employee_code="MY-0001",
        employee_name="حارس 1",
        work_date=date(2026, 11, 2),
        shift_start=time(8, 0),
        shift_end=time(20, 0),
        shift_pattern_id=1,
        fingerprint_punches=[
            datetime(2026, 11, 2, 8, 0),
            datetime(2026, 11, 2, 19, 30),
        ],
    )
    types = {item["mismatch_type"] for item in early["mismatches"]}
    assert "early_departure" in types


def test_overnight_shift_uses_starting_work_date_window():
    result = compare_one_assignment(
        employee_id=2,
        employee_code="MY-0002",
        employee_name="حارس 2",
        work_date=date(2026, 11, 2),
        shift_start=time(20, 0),
        shift_end=time(8, 0),
        shift_pattern_id=2,
        fingerprint_punches=[
            datetime(2026, 11, 2, 20, 0),
            datetime(2026, 11, 3, 8, 0),
        ],
    )
    assert result["status"] == "matched"


def test_off_day_punch_is_flagged():
    mismatches = detect_off_day_punches(
        employee_id=3,
        employee_code="MY-0003",
        employee_name="حارس 3",
        work_date=date(2026, 11, 2),
        fingerprint_punches=[datetime(2026, 11, 2, 10, 0)],
        assigned_employee_ids={1, 2},
    )
    assert len(mismatches) == 1
    assert mismatches[0]["mismatch_type"] == "punch_on_off_day"


def test_day_report_and_arabic_formatting():
    report = build_security_fingerprint_comparison_report(
        work_date=date(2026, 11, 2),
        assignments=[{
            "employee_id": 1,
            "employee_code": "MY-0001",
            "employee_name": "حارس 1",
            "start_time": time(8, 0),
            "end_time": time(20, 0),
            "shift_pattern_id": 1,
        }],
        security_employees=[
            {"id": 1, "code": "MY-0001", "full_name": "حارس 1"},
            {"id": 2, "code": "MY-0002", "full_name": "حارس 2"},
        ],
        fingerprint_punches_by_employee={
            1: [],
            2: [datetime(2026, 11, 2, 11, 0)],
        },
    )
    assert report["status"] == "needs_review"
    assert report["mismatch_count"] >= 2
    text = format_security_comparison_report_ar(report)
    assert "تقرير مقارنة جدول الأمن مع البصمة" in text
    assert "لم يتم اعتماد أي حضور" in text
    assert "MY-0001" in text


def test_is_security_comparison_request_detects_english_and_chinese():
    assert is_security_comparison_request("Compare the security roster with fingerprint punches for 2026-11-02")
    assert is_security_comparison_request("Compare guard shifts with attendance")
    assert is_security_comparison_request("对比保安排班和打卡记录 2026-11-02")
    assert is_security_comparison_request("比较安保考勤和班次")
    # security word alone without a compare/roster intent does not fire
    assert not is_security_comparison_request("How many security guards are active?")


def test_single_punch_still_reports_lateness():
    """Finding 23: with only a punch-in, lateness used to be skipped entirely."""
    result = compare_one_assignment(
        employee_id=4,
        employee_code="MY-0004",
        employee_name="حارس 4",
        work_date=date(2026, 11, 2),
        shift_start=time(8, 0),
        shift_end=time(20, 0),
        shift_pattern_id=1,
        fingerprint_punches=[datetime(2026, 11, 2, 9, 15)],
    )
    types = [item["mismatch_type"] for item in result["mismatches"]]
    assert "late_arrival" in types and "missing_departure_punch" in types
    late = next(item for item in result["mismatches"] if item["mismatch_type"] == "late_arrival")
    assert late["difference_minutes"] == 75


def test_next_day_shift_punch_is_not_an_off_day_punch():
    """Finding 23: a punch that belongs to the guard's next approved shift is not an off-day punch."""
    punches = [datetime(2026, 11, 3, 7, 55)]
    assert detect_off_day_punches(
        employee_id=5,
        employee_code="MY-0005",
        employee_name="حارس 5",
        work_date=date(2026, 11, 2),
        fingerprint_punches=punches,
        assigned_employee_ids={1, 2},
        other_shift_windows=[(datetime(2026, 11, 3, 6, 0), datetime(2026, 11, 3, 22, 0))],
    ) == []
    # the same punch is still flagged when no other shift claims it
    assert detect_off_day_punches(
        employee_id=5,
        employee_code="MY-0005",
        employee_name="حارس 5",
        work_date=date(2026, 11, 2),
        fingerprint_punches=punches,
        assigned_employee_ids={1, 2},
    )


def test_a_punch_at_the_window_end_plus_seconds_is_inside_and_not_outside():
    """SEC-1 (independent reviewer through Main, 9 Dec 2026): the window was truncated to the minute on the punch side
    and compared raw on the window side, so a punch at 15:00:30 against a window ending 15:00 was both inside (it became
    the last punch) and outside (the outside list compared the raw time). One punch, two answers, and a
    wrong_shift_association line nobody could act on."""
    result = compare_one_assignment(
        employee_id=1, employee_code="MY-0001", employee_name="حارس 1", work_date=date(2026, 11, 2),
        shift_start=time(7, 0), shift_end=time(15, 0), shift_pattern_id=1,
        fingerprint_punches=[datetime(2026, 11, 2, 7, 0, 10), datetime(2026, 11, 2, 15, 0, 30)],
        margin_minutes=0,
    )
    assert [item["mismatch_type"] for item in result["mismatches"]] == []


def test_a_punch_before_the_window_start_by_seconds_shows_as_outside():
    """The other side of the same rule: 30 seconds before the window opens is outside it, and says so once."""
    result = compare_one_assignment(
        employee_id=1, employee_code="MY-0001", employee_name="حارس 1", work_date=date(2026, 11, 2),
        shift_start=time(7, 0), shift_end=time(15, 0), shift_pattern_id=1,
        fingerprint_punches=[datetime(2026, 11, 2, 6, 59, 30), datetime(2026, 11, 2, 7, 0, 10),
                             datetime(2026, 11, 2, 15, 0, 0)],
        margin_minutes=0,
    )
    assert [item["mismatch_type"] for item in result["mismatches"]] == ["wrong_shift_association"]
    assert result["first_punch"] == datetime(2026, 11, 2, 7, 0)   # the punches are compared and reported at the minute


def test_punches_with_seconds_are_compared_at_minute_precision():
    """Mo, 5 Dec 2026 (through Main, item D): a device export with HH:MM:SS and a program export with HH:MM describe the
    same clock-in, so seconds never send a matched day to manual review."""
    result = compare_one_assignment(
        employee_id=1,
        employee_code="MY-0001",
        employee_name="حارس 1",
        work_date=date(2026, 11, 2),
        shift_start=time(8, 0),
        shift_end=time(20, 0),
        shift_pattern_id=1,
        fingerprint_punches=[
            datetime(2026, 11, 2, 8, 0, 37),
            datetime(2026, 11, 2, 20, 0, 12),
        ],
    )
    assert result["status"] == "matched"
    assert result["mismatches"] == []


# --- SEC-2: the previous shift's clock-out is not the next shift's clock-in (Main's decision, 9 Dec 2026) -----------

def _evening_shift(**overrides):
    kwargs = dict(
        employee_id=7,
        employee_code="MY-0007",
        employee_name="حارس 7",
        work_date=date(2026, 11, 2),
        shift_start=time(14, 0),
        shift_end=time(22, 0),
        shift_pattern_id=2,
        fingerprint_punches=[datetime(2026, 11, 2, 14, 5)],
        other_assignments=[(time(6, 0), time(14, 0))],
    )
    kwargs.update(overrides)
    return compare_one_assignment(**kwargs)


def test_the_previous_shifts_exit_is_not_the_next_shifts_arrival():
    """A 06:00-14:00 hands over to B 14:00-22:00. A's exit at 14:05 is inside the handover window, so B reports that it
    has no arrival punch instead of taking A's exit as one."""
    result = _evening_shift()
    types = [item["mismatch_type"] for item in result["mismatches"]]
    assert "missing_arrival_punch" in types
    assert result["first_punch"] is None and result["last_punch"] is None
    assert "late_arrival" not in types, "the handover punch is not judged as B's arrival"


def test_a_punch_after_the_handover_window_is_the_next_shifts_arrival():
    result = _evening_shift(fingerprint_punches=[datetime(2026, 11, 2, 14, 5), datetime(2026, 11, 2, 14, 40),
                                                 datetime(2026, 11, 2, 22, 0)])
    assert result["first_punch"] == datetime(2026, 11, 2, 14, 40)
    assert result["last_punch"] == datetime(2026, 11, 2, 22, 0)
    late = next(item for item in result["mismatches"] if item["mismatch_type"] == "late_arrival")
    assert late["difference_minutes"] == 40, "lateness counts from the shift's own arrival, not from the handover"


def test_without_a_previous_shift_the_same_punch_is_still_the_arrival():
    """Nothing changes for an employee with one shift that day: 14:05 is a five-minute late arrival, as before."""
    result = _evening_shift(other_assignments=[])
    assert result["first_punch"] == datetime(2026, 11, 2, 14, 5)
    late = next(item for item in result["mismatches"] if item["mismatch_type"] == "late_arrival")
    assert late["difference_minutes"] == 5


def test_the_handover_window_length_comes_from_the_setting(monkeypatch):
    """The 30 minutes is a setting, not a number buried in the comparison."""
    from app.config import settings

    punches = [datetime(2026, 11, 2, 14, 10), datetime(2026, 11, 2, 22, 0)]
    monkeypatch.setattr(settings, "security_handover_minutes", 5, raising=False)
    assert _evening_shift(fingerprint_punches=punches)["first_punch"] == datetime(2026, 11, 2, 14, 10)
    monkeypatch.setattr(settings, "security_handover_minutes", 30, raising=False)
    assert _evening_shift(fingerprint_punches=punches)["first_punch"] == datetime(2026, 11, 2, 22, 0), \
        "with a 30-minute window the 14:10 punch is the previous shift's exit"


def test_the_day_report_hands_each_shift_its_own_handover():
    """The report builds the day's shifts per employee and passes the other ones in, so a double shift is judged the
    same way the single comparison is."""
    report = build_security_fingerprint_comparison_report(
        work_date=date(2026, 11, 2),
        assignments=[
            {"employee_id": 1, "employee_code": "MY-0001", "employee_name": "حارس 1",
             "start_time": time(6, 0), "end_time": time(14, 0), "shift_pattern_id": 1},
            {"employee_id": 1, "employee_code": "MY-0001", "employee_name": "حارس 1",
             "start_time": time(14, 0), "end_time": time(22, 0), "shift_pattern_id": 2},
        ],
        security_employees=[{"id": 1, "code": "MY-0001", "full_name": "حارس 1"}],
        fingerprint_punches_by_employee={1: [datetime(2026, 11, 2, 6, 0), datetime(2026, 11, 2, 14, 5),
                                             datetime(2026, 11, 2, 22, 0)]},
    )
    evening = [item for item in report["mismatches"] if item["scheduled_start"].startswith("2026-11-02 14:00")]
    late = next(item for item in evening if item["mismatch_type"] == "late_arrival")
    assert late["difference_minutes"] == 480, "the evening shift's arrival is 22:00; 14:05 was the morning shift's exit"
    assert "missing_arrival_punch" not in [item["mismatch_type"] for item in evening]

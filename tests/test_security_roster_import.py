from datetime import date, time
from io import BytesIO

from openpyxl import Workbook
import pytest

from app.security_roster_import import parse_security_roster_xlsx


def _workbook_bytes(rows):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    output = BytesIO()
    wb.save(output)
    return output.getvalue()


ALIASES = {"Fayez": 11, "Yasser": 12, "Walid": 13}


def test_a_weekday_named_header_is_excused_only_in_the_day_column():
    """The day column may be headed with a weekday name; anywhere else such a header is an employee column like any
    other and is reported, never dropped."""
    excused = _workbook_bytes([
        ["اليوم", "التاريخ", "Fayez", "Yasser", "Walid"],
        [date(2026, 11, 1), date(2026, 11, 1), "OFF", time(20, 0), time(8, 0)],
    ])
    assert parse_security_roster_xlsx(excused, ALIASES)["status"] == "parsed_for_review"
    reported = _workbook_bytes([
        ["", "Date", "Fayez", "Yasser", "Walid", "Sunday"],
        ["", date(2026, 11, 1), "OFF", time(20, 0), time(8, 0), time(8, 0)],
    ])
    result = parse_security_roster_xlsx(reported, ALIASES)
    assert result["status"] == "needs_review"
    assert [(issue["reason"], issue["employee_header"]) for issue in result["issues"]] == [
        ("unknown_security_employee_header", "Sunday")]


def test_a_guard_named_like_a_weekday_keeps_his_column():
    aliases = {**ALIASES, "Sunday": 14}
    data = _workbook_bytes([
        ["Date", "Fayez", "Yasser", "Walid", "Sunday"],
        [date(2026, 11, 1), "OFF", time(20, 0), time(8, 0), time(16, 0)],
    ])
    result = parse_security_roster_xlsx(data, aliases)
    assert result["status"] == "parsed_for_review"
    assert result["records"][0]["roster"][14] == time(16, 0)


def test_parse_roster_distinguishes_off_from_midnight():
    data = _workbook_bytes([
        ["Date", "Fayez", "Yasser", "Walid"],
        [date(2026, 11, 1), "OFF", time(20, 0), time(8, 0)],
        [date(2026, 11, 2), time(0, 0), time(8, 0), time(16, 0)],
    ])
    result = parse_security_roster_xlsx(data, ALIASES)
    assert result["status"] == "parsed_for_review"
    assert result["records"][0]["roster"] == {
        11: "OFF", 12: time(20, 0), 13: time(8, 0)
    }
    assert result["records"][1]["roster"][11] == time(0, 0)


def test_invalid_cell_is_reported_not_guessed():
    data = _workbook_bytes([
        ["Date", "Fayez", "Yasser", "Walid"],
        [date(2026, 11, 1), "OFF", "unknown", time(8, 0)],
    ])
    result = parse_security_roster_xlsx(data, ALIASES)
    assert result["status"] == "needs_review"
    assert result["issues"][0]["reason"] == "missing_or_invalid_shift_value"


def test_duplicate_dates_are_reported():
    data = _workbook_bytes([
        ["Date", "Fayez", "Yasser", "Walid"],
        [date(2026, 11, 1), "OFF", time(20, 0), time(8, 0)],
        [date(2026, 11, 1), "OFF", time(20, 0), time(8, 0)],
    ])
    result = parse_security_roster_xlsx(data, ALIASES)
    assert result["status"] == "needs_review"
    assert any(x["reason"] == "duplicate_date" for x in result["issues"])


def test_unknown_employee_mapping_is_reported_for_two_person_active_team():
    data = _workbook_bytes([["Date", "Fayez", "Yasser", "Walid"]])
    result = parse_security_roster_xlsx(data, {"Fayez": 11, "Yasser": 12})
    assert result["status"] == "needs_review"
    assert result["records"] == []
    assert result["issues"][0]["reason"] == "unknown_security_employee_header"


def test_duplicate_employee_headers_are_reported_without_silently_collapsing():
    data = _workbook_bytes([
        ["Date", "Fayez", "Fayez", "Yasser", "Walid"],
        [date(2026, 11, 1), "OFF", time(8, 0), time(20, 0), time(8, 0)],
    ])
    result = parse_security_roster_xlsx(data, ALIASES)
    assert result["status"] == "needs_review"
    assert result["records"] == []
    assert any(
        issue["reason"] == "duplicate_employee_header"
        and issue["row"] == 1
        and issue["column"] == 3
        for issue in result["issues"]
    )


def test_employee_code_and_fingerprint_are_valid_exact_headers():
    from io import BytesIO
    from openpyxl import Workbook
    from app.security_roster_import import parse_security_roster_xlsx

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Date", "SEC-01", "FP-02", "Walid"])
    sheet.append([date(2026, 11, 1), "00:00", "08:00", "16:00"])
    output = BytesIO()
    workbook.save(output)
    parsed = parse_security_roster_xlsx(
        output.getvalue(),
        {
            "Fayez": 1, "SEC-01": 1,
            "Yasser": 2, "FP-02": 2,
            "Walid": 3,
        },
    )
    assert parsed["status"] == "parsed_for_review"
    assert parsed["employee_headers"] == {1: "SEC-01", 2: "FP-02", 3: "Walid"}
    assert len(parsed["records"]) == 1


def test_two_alias_columns_for_same_employee_are_rejected():
    from io import BytesIO
    from openpyxl import Workbook
    from app.security_roster_import import parse_security_roster_xlsx

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Date", "Fayez", "SEC-01", "Yasser", "Walid"])
    sheet.append([date(2026, 11, 1), "00:00", "08:00", "08:00", "16:00"])
    output = BytesIO()
    workbook.save(output)
    parsed = parse_security_roster_xlsx(
        output.getvalue(),
        {"Fayez": 1, "SEC-01": 1, "Yasser": 2, "Walid": 3},
    )
    assert parsed["status"] == "needs_review"
    assert parsed["records"] == []
    assert parsed["issues"][0]["reason"] == "duplicate_employee_header"


def test_header_only_workbook_is_not_reported_as_ready():
    data = _workbook_bytes([["Date", "Fayez", "Yasser", "Walid"]])
    result = parse_security_roster_xlsx(data, ALIASES)
    assert result["status"] == "needs_review"
    assert result["records"] == []
    assert result["issues"][0]["reason"] == "no_valid_roster_rows"


def test_normalized_alias_collision_is_rejected_before_parsing():
    data = _workbook_bytes([["Date", "Fayez", "Yasser", "Walid"]])
    with pytest.raises(ValueError, match="employee_aliases_contain_normalization_collisions"):
        parse_security_roster_xlsx(
            data,
            {
                " Fayez ": 1,
                "fayez": 2,
                "Yasser": 2,
                "Walid": 3,
            },
        )


def test_auto_detection_skips_header_only_sheet_and_uses_later_roster_sheet():
    workbook = Workbook()
    first = workbook.active
    first.title = "Instructions"
    first.append(["Date", "Fayez", "Yasser", "Walid"])
    second = workbook.create_sheet("November")
    second.append(["Date", "Fayez", "Yasser", "Walid"])
    second.append([date(2026, 11, 1), "OFF", time(20, 0), time(8, 0)])
    output = BytesIO()
    workbook.save(output)

    parsed = parse_security_roster_xlsx(output.getvalue(), ALIASES)

    assert parsed["sheet_name"] == "November"
    assert parsed["status"] == "parsed_for_review"
    assert len(parsed["records"]) == 1
    assert parsed["records"][0]["work_date"] == date(2026, 11, 1)


def test_explicit_header_only_sheet_is_not_silently_replaced():
    workbook = Workbook()
    first = workbook.active
    first.title = "Instructions"
    first.append(["Date", "Fayez", "Yasser", "Walid"])
    second = workbook.create_sheet("November")
    second.append(["Date", "Fayez", "Yasser", "Walid"])
    second.append([date(2026, 11, 1), "OFF", time(20, 0), time(8, 0)])
    output = BytesIO()
    workbook.save(output)

    parsed = parse_security_roster_xlsx(
        output.getvalue(), ALIASES, sheet_name="Instructions"
    )

    assert parsed["sheet_name"] == "Instructions"
    assert parsed["status"] == "needs_review"
    assert parsed["records"] == []
    assert parsed["issues"][0]["reason"] == "no_valid_roster_rows"


def test_roster_import_accepts_two_active_security_employees():
    data = _workbook_bytes([
        ["Date", "Fayez", "Yasser"],
        [date(2026, 11, 1), time(0, 0), time(12, 0)],
    ])
    result = parse_security_roster_xlsx(data, {"Fayez": 11, "Yasser": 12})
    assert result["status"] == "parsed_for_review"
    assert result["records"][0]["roster"] == {11: time(0, 0), 12: time(12, 0)}


def _guard_sheets_bytes(sheets):
    """A one-sheet-per-guard month file: a header naming one guard beside one date column, then dated rows."""
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(["Date", name])
        for work_date, shift in rows:
            ws.append([work_date, shift])
    output = BytesIO()
    wb.save(output)
    return output.getvalue()


DECEMBER = [date(2026, 12, day) for day in range(1, 32)]


def _december_sheets(drop=None, replace=None, start=None):
    """Three guards over December, with one date dropped, one replaced, or one guard starting late."""
    sheets = {}
    for name in ALIASES:
        rows = []
        for work_date in DECEMBER:
            if drop == (name, work_date):
                continue
            if start and name == start[0] and work_date < start[1]:
                continue
            if replace and name == replace[0] and work_date == replace[1]:
                rows.append((replace[2], time(8, 0)))
                continue
            rows.append((work_date, time(8, 0)))
        sheets[name] = rows
    return _guard_sheets_bytes(sheets)


def test_a_date_one_guard_is_missing_is_named_with_the_date_and_the_guard():
    """A date absent from one guard's sheet used to leave the whole day out of the records with nothing said, so the
    month read one day short and the preview looked complete (15 Dec 2026)."""
    parsed = parse_security_roster_xlsx(_december_sheets(drop=("Yasser", date(2026, 12, 2))), ALIASES)
    named = [issue for issue in parsed["issues"] if issue.get("code") == "missing_date_for_guard"]
    assert named, parsed["issues"]
    assert [(issue["date"], issue["employee_header"]) for issue in named] == [("2026-12-02", "Yasser")]
    assert named[0]["row"] is not None, named[0]
    assert parsed["status"] == "needs_review"
    assert len(parsed["records"]) == 30


def test_a_date_changed_outside_the_month_is_named_with_the_month_and_the_date():
    """Changing one guard's date to the next month removed 01/12 from the file and put a January row in a December file.
    Both are now said out loud, and the January date carries the month the file is for."""
    parsed = parse_security_roster_xlsx(
        _december_sheets(replace=("Fayez", date(2026, 12, 1), date(2027, 1, 1))), ALIASES)
    outside = [issue for issue in parsed["issues"] if issue.get("code") == "date_outside_the_month"]
    assert outside and outside[0]["date"] == "2027-01-01" and outside[0]["month"] == "2026-12", parsed["issues"]
    # The route refuses the file on this issue before any note is drawn, so the issue carries the month and the date as
    # fields and the sentence is the wrong-month one the screen already has.
    assert outside[0]["reason"] == "date_outside_the_month"
    missing = [issue for issue in parsed["issues"] if issue.get("code") == "missing_date_for_guard"]
    assert ("2026-12-01", "Fayez") in [(issue["date"], issue["employee_header"]) for issue in missing]


def test_a_guard_who_started_mid_month_is_named_and_does_not_contradict_the_rest():
    """A new guard has no rows before his first day. That is legitimate, so it is named per date and nothing else in the
    month is touched: the days after he started carry no issue at all."""
    parsed = parse_security_roster_xlsx(_december_sheets(start=("Walid", date(2026, 12, 15))), ALIASES)
    named = [(issue["date"], issue["employee_header"]) for issue in parsed["issues"]
             if issue.get("code") == "missing_date_for_guard"]
    assert named == [(f"2026-12-{day:02d}", "Walid") for day in range(1, 15)], named
    assert parsed["status"] == "needs_review"


def test_a_whole_day_erased_from_the_single_grid_is_named_with_the_row_that_follows_it():
    """The older single-grid layout dates each row, so a deleted row leaves no trace at all: the dates either side are
    there and the month reads one day short."""
    rows = [["اليوم", "التاريخ", "Fayez", "Yasser", "Walid"]]
    for work_date in DECEMBER:
        if work_date == date(2026, 12, 3):
            continue
        rows.append([work_date, work_date, time(8, 0), time(20, 0), "OFF"])
    parsed = parse_security_roster_xlsx(_workbook_bytes(rows), ALIASES)
    named = [issue for issue in parsed["issues"] if issue.get("code") == "missing_date_in_the_month"]
    assert [issue["date"] for issue in named] == ["2026-12-03"], parsed["issues"]
    assert named[0]["row"] == 4, named[0]


def test_the_three_new_notes_read_in_every_language_and_name_what_they_say():
    """A note that renders "{date}" is a note nobody can act on, and a note without the guard's name sends HR hunting."""
    from app.attendance_reasons import reason_text

    from app.attendance_reasons import format_reason

    for language, date_text in (("ar", "02/12/2026"), ("en", "02/12/2026"), ("zh", "02/12/2026")):
        # A guard's name is a value, not a field of a joined string: this one carries a colon and must survive whole.
        guard = "Yasser: Night Shift"
        guard_note = format_reason("missing_date_for_guard", language, date=date_text, employee=guard)
        assert date_text in guard_note and guard in guard_note, (language, guard_note)
        assert "{" not in guard_note, (language, guard_note)
        day_note = format_reason("missing_date_in_the_month", language, date=date_text)
        assert date_text in day_note and "{" not in day_note, (language, day_note)
    # The wrong-month sentence must not tell a hand-made file it was exported.
    wrong_month = reason_text("security_roster_month_mismatch:2026-12:01/01/2027", "ar")
    assert "2026-12" in wrong_month and "01/01/2027" in wrong_month
    assert "مُصدَّر" not in wrong_month, wrong_month


def test_a_file_that_is_not_a_workbook_is_still_reported_as_the_operators_file():
    with pytest.raises(ValueError) as raised:
        parse_security_roster_xlsx(b"not a workbook at all", {"guard one": 1, "guard two": 2})
    assert "invalid_or_unsupported_excel_workbook" in str(raised.value)


def test_a_fault_inside_the_reader_is_not_reported_as_the_operators_file(monkeypatch):
    """A bug in this code must surface as one, not as "your file is unreadable" (16 Dec 2026)."""
    def boom(*_args, **_kwargs):
        raise TypeError("a fault in the reader, not in the file")

    monkeypatch.setattr("app.security_roster_import.load_workbook", boom)
    with pytest.raises(TypeError):
        parse_security_roster_xlsx(b"anything", {"guard one": 1, "guard two": 2})

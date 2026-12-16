import sys
from datetime import date, datetime, time
from io import BytesIO

from openpyxl import Workbook
import pytest

from app import attendance_import
from app.attendance_import import parse_attendance_workbook


ALIASES = {
    "SEC-01": 1,
    "Fayez": 1,
    "FP-02": 2,
    "Yasser": 2,
    "FP-03": 3,
    "Walid": 3,
}


def workbook_bytes(sheets):
    workbook = Workbook()
    first = workbook.active
    first.title = sheets[0][0]
    for row in sheets[0][1]:
        first.append(row)
    for title, rows in sheets[1:]:
        sheet = workbook.create_sheet(title)
        for row in rows:
            sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_program_report_parses_exact_employee_code_and_in_out_without_mutating_source():
    raw = workbook_bytes([("Sheet1", [
        ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
        ["SEC-01", "Fayez", date(2026, 11, 1), time(8, 2), time(16, 5)],
    ])])
    parsed = parse_attendance_workbook(raw, "1-11-2026.xlsx", "program_report", ALIASES)

    assert parsed["period_start"] == date(2026, 11, 1)
    assert parsed["period_end"] == date(2026, 11, 1)
    assert len(parsed["events"]) == 2
    assert parsed["events"][0]["employee_id"] == 1
    assert parsed["events"][0]["event_type"] == "IN"
    assert parsed["events"][0]["punch_at"] == datetime(2026, 11, 1, 8, 2)
    assert parsed["events"][1]["event_type"] == "OUT"
    assert parsed["issues"] == []


def test_fingerprint_report_preserves_all_times_in_one_cell_and_all_sheets():
    raw = workbook_bytes([
        ("Schedule Infor.", [["instructions"]]),
        ("Att.log report", [
            ["AC-No.", "Name", "Date", "Check Time"],
            ["FP-02", "Yasser", date(2026, 11, 1), "00:25 07:50 16:09"],
        ]),
    ])
    parsed = parse_attendance_workbook(raw, "1_StandardReport.xlsx", "fingerprint", ALIASES)

    assert parsed["sheet_count"] == 2
    assert len(parsed["events"]) == 3
    assert [item["punch_at"].time() for item in parsed["events"]] == [
        time(0, 25), time(7, 50), time(16, 9)
    ]
    assert {item["source_sheet"] for item in parsed["events"]} == {"Att.log report"}
    assert {item["source_row"] for item in parsed["events"]} == {2}


def test_unknown_employee_is_reported_and_never_fuzzy_matched():
    raw = workbook_bytes([("Att.log report", [
        ["AC-No.", "Name", "Date", "Check Time"],
        ["FP-UNKNOWN", "Yasser Similar", date(2026, 11, 1), "07:50"],
    ])])
    parsed = parse_attendance_workbook(raw, "fingerprint.xlsx", "fingerprint", ALIASES)

    assert len(parsed["events"]) == 1
    assert parsed["events"][0]["employee_id"] is None
    assert parsed["events"][0]["raw_employee_code"] == "FP-UNKNOWN"
    assert parsed["events"][0]["punch_at"] == datetime(2026, 11, 1, 7, 50)
    assert parsed["issues"][0]["reason"] == "unknown_employee"
    assert parsed["period_start"] == date(2026, 11, 1)
    assert parsed["period_end"] == date(2026, 11, 1)


def test_invalid_time_is_reported_instead_of_fabricated():
    raw = workbook_bytes([("Sheet1", [
        ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
        ["SEC-01", "Fayez", date(2026, 11, 1), "not-a-time", time(16, 0)],
    ])])
    parsed = parse_attendance_workbook(raw, "program.xlsx", "program_report", ALIASES)

    assert len(parsed["events"]) == 1
    assert parsed["events"][0]["event_type"] == "OUT"
    assert parsed["issues"][0]["reason"] == "invalid_time_value"


def test_rejects_unknown_extension_and_empty_file():
    with pytest.raises(ValueError, match="empty_attendance_file"):
        parse_attendance_workbook(b"", "x.xlsx", "fingerprint", ALIASES)
    with pytest.raises(ValueError, match="unsupported_attendance_file_extension"):
        parse_attendance_workbook(b"abc", "x.txt", "fingerprint", ALIASES)



def test_auto_detection_skips_header_only_sheet_and_reads_later_data_sheet():
    raw = workbook_bytes([
        ("Instructions", [
            ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
        ]),
        ("November", [
            ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
            ["SEC-01", "Fayez", date(2026, 11, 1), time(8, 2), time(16, 5)],
        ]),
    ])
    parsed = parse_attendance_workbook(
        raw, "program-multisheet.xlsx", "program_report", ALIASES
    )

    assert parsed["sheet_count"] == 2
    assert len(parsed["events"]) == 2
    assert {item["source_sheet"] for item in parsed["events"]} == {"November"}
    assert parsed["period_start"] == date(2026, 11, 1)
    assert parsed["period_end"] == date(2026, 11, 1)
    assert parsed["issues"] == []


def test_fingerprint_att_log_matrix_parses_day_columns_and_concatenated_tokens():
    days = list(range(1, 32))
    rows = [
        ["Attendance Record Report"],
        ["Stat.Date:", "2026-10-01 ~ 2026-10-31"],
        ["Att. Time", None, "2026-10-01 ~ 2026-10-31"],
        days,
        ["ID:", None, 1.0, None, None, None, None, None, "Name:", None, "Employee One"],
        ["00:2507:5016:09", "15:48 23:54"] + [None] * 29,
        ["ID:", None, "5", None, None, None, None, None, "Name:", None, "Employee Two"],
        ["08:0208:0216:5816:58"] + [None] * 30,
        ["ID:", None, "999", None, None, None, None, None, "Name:", None, "Unknown Employee"],
        ["08:00"] + [None] * 30,
    ]
    report_range = "2026-10-01 ~ 2026-10-31"
    raw = workbook_bytes([
        ("Schedule Infor.", [
            ["Schedule Information Report"], ["Stat.Date:", report_range],
            ["ID", "Name", "Department"] + days,
        ]),
        ("Att. Stat.", [
            ["Statistical Report of Attendance"], ["Stat.Date:", report_range],
            ["ID", "Name", "Department"],
        ]),
        ("Att.log report", rows),
        ("Exception Stat.", [
            ["Exception Statistic Report"], ["Stat.Date:", report_range],
            ["ID", "Name", "Department", "Date"],
        ]),
    ])
    parsed = parse_attendance_workbook(
        raw, "1_StandardReport.xlsx", "fingerprint",
        {"1": 101, "Employee One": 101, "5": 105, "Employee Two": 105},
    )

    assert parsed["sheet_count"] == 4
    assert parsed["period_start"] == date(2026, 10, 1)
    assert parsed["period_end"] == date(2026, 10, 31)
    assert len(parsed["events"]) == 8
    assert [event["punch_at"].time() for event in parsed["events"][:5]] == [
        time(0, 25), time(7, 50), time(16, 9), time(15, 48), time(23, 54)
    ]
    assert [event["punch_at"] for event in parsed["events"][3:5]] == [
        datetime(2026, 10, 2, 15, 48), datetime(2026, 10, 2, 23, 54)
    ]
    assert [event["punch_at"].time() for event in parsed["events"][5:7]] == [
        time(8, 2), time(16, 58)
    ]
    assert [event["punch_at"].time() for event in parsed["events"][7:]] == [time(8, 0)]
    assert [event["employee_id"] for event in parsed["events"]] == [
        101, 101, 101, 101, 101, 105, 105, None
    ]
    assert parsed["events"][0]["source_sheet"] == "Att.log report"
    assert parsed["events"][0]["source_row"] == 6
    assert parsed["events"][0]["raw_timestamp"] == "00:2507:5016:09"
    assert [issue["reason"] for issue in parsed["issues"]].count("unknown_employee") == 1
    assert [issue["reason"] for issue in parsed["issues"]].count("duplicate_punch") == 2



def test_csv_with_arabic_headers_and_utf8_bom_is_parsed():
    raw = (
        "رقم الموظف;اسم الموظف;التاريخ;وقت الحضور;وقت الانصراف\n"
        "SEC-01;فايز;٢٠٢٦-١١-٠١;٠٨:٠٢;١٦:٠٥\n"
    ).encode("utf-8-sig")
    parsed = parse_attendance_workbook(raw, "attendance.csv", "program_report", {
        "SEC-01": 1, "فايز": 1,
    })
    assert len(parsed["events"]) == 2
    assert parsed["events"][0]["employee_id"] == 1
    assert parsed["events"][0]["punch_at"] == datetime(2026, 11, 1, 8, 2)
    assert parsed["events"][1]["event_type"] == "OUT"
    assert parsed["issues"] == []


def test_csv_detects_invalid_date_and_duplicate_punch_rows():
    raw = (
        "Employee ID,Employee Name,Date,Clock In,Clock Out\n"
        "SEC-01,Fayez,2026-11-01,08:00,16:00\n"
        "SEC-01,Fayez,2026-11-01,08:00,16:00\n"
        "SEC-01,Fayez,not-a-date,08:10,16:10\n"
    ).encode("utf-8")
    parsed = parse_attendance_workbook(raw, "attendance.csv", "program_report", ALIASES)
    assert len(parsed["events"]) == 2
    assert any(issue["reason"] == "duplicate_punch" for issue in parsed["issues"])
    assert any(issue["reason"] == "invalid_or_missing_date" for issue in parsed["issues"])


def test_malformed_or_unrecognized_csv_is_rejected():
    with pytest.raises(ValueError, match="attendance_headers_not_found"):
        parse_attendance_workbook(
            b"one;two;three\n1;2;3\n", "bad.csv", "program_report", ALIASES
        )
    with pytest.raises(ValueError, match="invalid_csv_file"):
        parse_attendance_workbook(
            b'Employee ID,Date,Clock In,Clock Out\n"SEC-01,2026-11-01,08:00,16:00\n',
            "bad.csv", "program_report", ALIASES
        )


def test_xlsx_attendance_import_still_works_with_csv_support():
    raw = workbook_bytes([("Sheet1", [
        ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
        ["SEC-01", "Fayez", date(2026, 11, 1), time(8, 2), time(16, 5)],
    ])])
    parsed = parse_attendance_workbook(raw, "legacy-report.xlsx", "program_report", ALIASES)
    assert len(parsed["events"]) == 2
    assert parsed["events"][0]["punch_at"] == datetime(2026, 11, 1, 8, 2)


def test_csv_supports_windows_1256_arabic_encoding():
    raw = (
        "رقم الموظف;اسم الموظف;التاريخ;وقت الحضور;وقت الانصراف\n"
        "SEC-01;فايز;2026-11-01;08:00;16:00\n"
    ).encode("cp1256")
    parsed = parse_attendance_workbook(raw, "attendance.csv", "program_report", {
        "SEC-01": 1, "فايز": 1,
    })
    assert len(parsed["events"]) == 2
    assert parsed["events"][0]["employee_id"] == 1


def test_csv_rejects_rows_with_inconsistent_column_counts():
    raw = (
        "Employee ID,Employee Name,Date,Clock In,Clock Out\n"
        "SEC-01,Fayez,2026-11-01,08:00,16:00,EXTRA\n"
    ).encode("utf-8")
    parsed = parse_attendance_workbook(raw, "attendance.csv", "program_report", ALIASES)
    assert parsed["events"] == []
    assert parsed["issues"][0]["reason"] == "invalid_row_column_count"


def _grid(rows, cols):
    pad = [""] * (cols - 6) + ["note"] if cols > 5 else []  # real content in the last column, so the width is real
    return [["AC-No.", "Name", "Date", "Clock In", "Clock Out"] + pad] + [["SEC-01", "Fayez", "2026-11-01", "08:00", "16:00"] + pad] * rows


@pytest.mark.parametrize("source", ["program_report", "fingerprint"])
def test_ordinary_xlsx_path_refuses_too_many_rows_and_columns(source):
    from app.attendance_import import RAW_MAX_COLUMNS, RAW_MAX_ROWS
    with pytest.raises(ValueError, match="attendance_file_limits"):
        parse_attendance_workbook(workbook_bytes([("S", _grid(RAW_MAX_ROWS + 1, 5))]), "x.xlsx", source, ALIASES)
    with pytest.raises(ValueError, match="attendance_file_limits"):
        parse_attendance_workbook(workbook_bytes([("S", _grid(2, RAW_MAX_COLUMNS + 1))]), "x.xlsx", source, ALIASES)


@pytest.mark.parametrize("source", ["program_report", "fingerprint"])
def test_csv_over_the_size_cap_is_refused_before_decoding(source):
    from app.attendance_import import ATTENDANCE_CSV_MAX_BYTES
    with pytest.raises(ValueError, match="attendance_file_limits"):
        parse_attendance_workbook(b"AC-No.,Name\n" + b"x" * ATTENDANCE_CSV_MAX_BYTES, "x.csv", source, ALIASES)


def test_ordinary_csv_row_cap_and_catalog_entries_in_three_languages():
    from app.attendance_import import RAW_MAX_ROWS
    from app.i18n import EN, ZH
    raw = ("AC-No.,Name,Date,Clock In,Clock Out\n" + "SEC-01,Fayez,2026-11-01,08:00,16:00\n" * (RAW_MAX_ROWS + 1)).encode()
    with pytest.raises(ValueError, match="attendance_file_limits"):
        parse_attendance_workbook(raw, "x.csv", "program_report", ALIASES)
    from app.main import ATTENDANCE_UPLOAD_ERRORS
    ar = ATTENDANCE_UPLOAD_ERRORS["attendance_file_limits"]
    assert EN[ar] and ZH[ar] and EN[ar] != ar


@pytest.mark.parametrize("source", ["program_report", "fingerprint"])
def test_five_column_table_with_a_styled_empty_cell_at_column_300_still_parses(source):
    from openpyxl.styles import PatternFill
    wb = Workbook()
    ws = wb.active
    for row in [["AC-No.", "Name", "Date", "Clock In", "Clock Out"], ["SEC-01", "Fayez", "2026-11-01", "08:00", "16:00"]]:
        ws.append(row)
    ws.cell(row=1, column=300).fill = PatternFill("solid", fgColor="FFFF00")
    ws.cell(row=2, column=300).fill = PatternFill("solid", fgColor="FFFF00")
    out = BytesIO()
    wb.save(out)
    parsed = parse_attendance_workbook(out.getvalue(), "x.xlsx", source, ALIASES)
    assert parsed["events"]


def test_csv_trailing_empty_columns_do_not_count_toward_the_column_cap():
    raw = ("AC-No.,Name,Date,Clock In,Clock Out" + "," * 300 + "\nSEC-01,Fayez,2026-11-01,08:00,16:00" + "," * 300 + "\n").encode()
    assert parse_attendance_workbook(raw, "x.csv", "program_report", ALIASES)["events"]


def test_corrupt_xlsx_is_refused_with_a_controlled_error_not_a_zip_crash():
    """Finding 9 addition: a corrupt .xlsx used to raise BadZipFile and become a 500."""
    from app import attendance_import  # noqa: F401
    with pytest.raises(ValueError) as raised:
        parse_attendance_workbook(b"PK\x03\x04broken", "broken.xlsx", "program_report", ALIASES)
    assert "invalid_or_unsupported_excel_workbook" in str(raised.value)


def _rebuild_zip(raw, member, replacement):
    from zipfile import ZipFile, ZIP_DEFLATED
    source = ZipFile(BytesIO(raw))
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == member:
                data = replacement(data)
            target.writestr(item, data)
    return output.getvalue()


@pytest.mark.parametrize("member,replacement", [
    ("xl/worksheets/sheet1.xml", lambda data: b"<worksheet><sheetData>not closed"),
    ("xl/workbook.xml", lambda data: data[: max(1, len(data) // 2)]),
])
def test_lazily_parsed_corrupt_parts_are_refused_with_the_supported_file_message(member, replacement):
    """read_only=True parses each worksheet lazily, so a corrupt sheet or a truncated
    workbook.xml only fails while iterating; both escaped as ParseError and became a 500."""
    from zipfile import ZipFile
    raw = workbook_bytes([("Sheet1", [
        ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
        ["SEC-01", "Fayez", date(2026, 11, 1), time(8, 2), time(16, 5)],
    ])])
    assert member in ZipFile(BytesIO(raw)).namelist()
    corrupt = _rebuild_zip(raw, member, replacement)
    with pytest.raises(ValueError) as raised:
        parse_attendance_workbook(corrupt, "corrupt.xlsx", "program_report", ALIASES)
    assert "invalid_or_unsupported_excel_workbook" in str(raised.value)


def test_a_text_time_cell_honours_am_and_pm():
    """LL-H11: "02:30 PM" is 14:30, not 02:30. A 12-hour text cell must not shift the whole shift."""
    from app.attendance_import import _time_tokens
    assert _time_tokens("02:30 PM") == [time(14, 30)]
    assert _time_tokens("02:30 p.m.") == [time(14, 30)]
    assert _time_tokens("2:30PM") == [time(14, 30)]
    assert _time_tokens("12:15 AM") == [time(0, 15)]
    assert _time_tokens("12:45 PM") == [time(12, 45)]
    assert _time_tokens("09:05 a.m.") == [time(9, 5)]
    assert _time_tokens("14:30") == [time(14, 30)]                       # 24-hour text is unchanged
    assert _time_tokens(time(14, 30)) == [time(14, 30)]                  # a real Excel time cell
    assert _time_tokens(datetime(2026, 11, 1, 14, 30)) == [time(14, 30)]
    assert _time_tokens(870 / 1440) == [time(14, 30)]                    # an Excel day fraction
    # Two times with one marker is ambiguous, so the 24-hour reading it already has is kept.
    assert _time_tokens("08:00 - 17:00 PM") == [time(8, 0), time(17, 0)]


def test_an_afternoon_text_cell_imports_as_the_afternoon():
    raw = workbook_bytes([("Sheet1", [
        ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
        ["SEC-01", "Fayez", date(2026, 11, 1), "02:30 PM", "11:00 PM"],
    ])])
    parsed = parse_attendance_workbook(raw, "program.xlsx", "program_report", ALIASES)
    assert [item["punch_at"] for item in parsed["events"]] == [
        datetime(2026, 11, 1, 14, 30), datetime(2026, 11, 1, 23, 0)
    ]
    assert parsed["issues"] == []


def test_import_issue_line_is_a_translated_sentence_not_a_local_arabic_dict():
    """The issues list read from a dict of Arabic strings written inside the route.

    Only the Arabic page was readable: the English and Chinese pages showed the Arabic sentence next to
    translated "Sheet" and "Row" labels. The line now goes through reason_text, which carries all three
    languages for every issue code the importer emits.
    """
    import re
    from starlette.requests import Request
    from app.main import templates
    from app.i18n import translate_html

    def render(language):
        request = Request({'type': 'http', 'method': 'GET', 'path': '/attendance/import', 'headers': [],
                           'query_string': b'', 'session': {},
                           'state': {'language': language, 'admin_role': 'system_admin'}})
        from app.attendance_import import ATTENDANCE_CSV_MAX_BYTES
        from app.upload_limits import upload_limit_parts

        return templates.env.get_template('attendance_import.html').render(
            request=request, admin='render-admin', csrf_token='synthetic', error=None, batch=None,
            upload_limit=upload_limit_parts(ATTENDANCE_CSV_MAX_BYTES),
            issues=[{'sheet': 'Att.log report', 'row': 6, 'reason': 'invalid_time_value', 'value': '99:99'}])

    assert 'وقت بصمة غير صالح: 99:99' in render('ar')
    for language, expected in (('en', 'Invalid punch time: 99:99'), ('zh', '打卡时间无效: 99:99')):
        out = translate_html(render(language), language)
        assert expected in out, (language, expected)
        assert not re.search('[\u0600-\u06ff]', out), re.findall('[\u0600-\u06ff][^<]*', out)


def test_an_employee_block_with_no_data_row_is_reported_without_raw_evidence():
    """The ordinary reader reported nothing when an employee's block had no data row under it: the issues were only
    recorded in the raw-evidence copy, so a guard whose row was missing simply vanished (15 Dec 2026)."""
    days = list(range(1, 32))
    rows = [
        ["Attendance Record Report"],
        ["Stat.Date:", "2026-10-01 ~ 2026-10-31"],
        ["Att. Time", None, "2026-10-01 ~ 2026-10-31"],
        days,
        ["ID:", None, 1.0, None, None, None, None, None, "Name:", None, "Employee One"],
        ["08:00"] + [None] * 30,
        ["ID:", None, "FP-02", None, None, None, None, None, "Name:", None, "Yasser"],
        ["ID:", None, "FP-03", None, None, None, None, None, "Name:", None, "Walid"],
        ["09:00"] + [None] * 30,
    ]
    raw = workbook_bytes([("Att.log report", rows)])
    parsed = parse_attendance_workbook(raw, "1_StandardReport.xlsx", "fingerprint", ALIASES)
    missing = [issue for issue in parsed["issues"] if issue["reason"] == "missing_employee_data_row"]
    assert missing and missing[0]["row"] == 7, parsed["issues"]
    assert missing[0]["employee_id"] == 2, missing[0]


def test_a_serial_date_with_no_legacy_reader_installed_is_refused_not_read_as_no_date(monkeypatch):
    """A missing xlrd used to turn every serial date cell into None, so a whole day left the import silently.

    Mo's rule: a day that disappears from the import must never do it quietly (16 Dec 2026).
    """
    monkeypatch.setitem(sys.modules, "xlrd", None)
    with pytest.raises(ValueError, match="legacy_xls_support_not_installed"):
        attendance_import._date_value(45000)


def test_a_serial_the_sheet_cannot_mean_is_one_unreadable_cell_not_a_stopped_import():
    assert attendance_import._date_value(0) is None          # no serial date at all
    assert attendance_import._date_value(10 ** 9) is None     # a serial past any real date: xlrd refuses it

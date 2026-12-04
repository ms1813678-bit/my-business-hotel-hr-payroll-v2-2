"""Mo, 5 Dec 2026 00:40 (through Main, option 1): a 12-hour text time is read as the afternoon it means.

The program-report path already honored AM/PM. The fingerprint evidence reader and the matrix reader did not: they stored
"02:30 PM" as 02:30 and flagged "PM" as unreadable. Both now read it as 14:30, with the 12 AM and 12 PM edges pinned.
"""
from datetime import date, datetime, time

from app.attendance_import import _evidence_time_tokens, _matrix_time_tokens, parse_attendance_workbook
from tests.test_attendance_import import ALIASES, workbook_bytes


def test_the_evidence_reader_honors_am_pm():
    assert _evidence_time_tokens("02:30 PM") == ([time(14, 30)], False)
    assert _evidence_time_tokens("09:05 a.m.") == ([time(9, 5)], False)
    assert _evidence_time_tokens("02:30 م") == ([time(14, 30)], False)
    assert _evidence_time_tokens("09:05 ص") == ([time(9, 5)], False)


def test_the_matrix_reader_honors_am_pm():
    assert _matrix_time_tokens("02:30 PM") == [time(14, 30)]
    assert _matrix_time_tokens("11:00 PM") == [time(23, 0)]
    assert _matrix_time_tokens("02:30 م") == [time(14, 30)]


def test_twelve_am_is_midnight_and_twelve_pm_is_noon():
    for reader in (lambda v: _evidence_time_tokens(v)[0], _matrix_time_tokens):
        assert reader("12:00 AM") == [time(0, 0)]
        assert reader("12:30 AM") == [time(0, 30)]
        assert reader("12:00 PM") == [time(12, 0)]
        assert reader("12:45 PM") == [time(12, 45)]
        assert reader("11:59 PM") == [time(23, 59)]
        assert reader("01:00 PM") == [time(13, 0)]


def test_a_24_hour_cell_and_an_ambiguous_cell_are_unchanged():
    assert _evidence_time_tokens("14:30") == ([time(14, 30)], False)
    assert _matrix_time_tokens("14:30") == [time(14, 30)]
    assert _evidence_time_tokens("14:30 PM")[0] == [time(14, 30)]      # already 24-hour, so the marker changes nothing
    # Two times and one marker stay the 24-hour reading they already have.
    assert _evidence_time_tokens("08:00 - 17:00 PM")[0] == [time(8, 0), time(17, 0)]


def test_the_fingerprint_report_imports_a_twelve_hour_cell_as_the_afternoon():
    raw = workbook_bytes([("Sheet1", [
        ["AC-No.", "Name", "Date", "Clock In", "Clock Out"],
        ["SEC-01", "Fayez", date(2026, 11, 1), "02:30 PM", "12:00 AM"],
    ])])
    parsed = parse_attendance_workbook(raw, "program.xlsx", "program_report", ALIASES)
    # The program-report reader keeps the date the sheet gives; an overnight roll is a separate decision and unchanged.
    assert [item["punch_at"] for item in parsed["events"]] == [
        datetime(2026, 11, 1, 14, 30), datetime(2026, 11, 1, 0, 0)
    ]

"""Mo 19:54 "1": slash dates are always dd/mm. A text date valid ONLY as mm/dd rejects the whole file."""
from datetime import date, time

import pytest

from app.attendance_import import parse_attendance_workbook
from tests.test_attendance_import import ALIASES, workbook_bytes

HEAD = ["AC-No.", "Name", "Date", "Clock In", "Clock Out"]


def _parse(*dates):
    rows = [HEAD] + [["SEC-01", "Fayez", d, time(8, 0), time(16, 0)] for d in dates]
    return parse_attendance_workbook(workbook_bytes([("Sheet1", rows)]), "att.xlsx", "program_report", ALIASES)


def test_slash_date_is_day_first():
    parsed = _parse("03/04/2026")                     # 3 April, not 4 March
    assert parsed["period_start"] == parsed["period_end"] == date(2026, 4, 3)
    assert parsed["issues"] == []


def test_valid_day_first_with_day_above_12_still_reads():
    assert _parse("13/04/2026")["period_start"] == date(2026, 4, 13)


def test_text_date_valid_only_as_month_first_rejects_whole_file():
    with pytest.raises(ValueError, match='attendance_date_month_first'):
        _parse("01/04/2026", "04/13/2026", "02/04/2026")      # good rows before and after do not save the file


def test_real_excel_date_cells_unaffected():
    parsed = _parse(date(2026, 4, 13), date(2026, 4, 3))
    assert [e["punch_at"].date() for e in parsed["events"] if e["event_type"] == "IN"] == [date(2026, 4, 13), date(2026, 4, 3)]


def test_other_text_formats_unchanged():
    assert _parse("2026-04-13")["period_start"] == date(2026, 4, 13)
    assert _parse("13-04-2026")["period_start"] == date(2026, 4, 13)
    assert _parse("١٣/٠٤/٢٠٢٦")["period_start"] == date(2026, 4, 13)       # Arabic digits, day first


def test_slash_garbage_is_still_a_row_issue_not_a_file_rejection():
    parsed = _parse("31/02/2026", "01/04/2026")         # invalid both ways
    assert any(i["reason"] == "invalid_or_missing_date" for i in parsed["issues"])


def test_upload_route_message_is_clear_and_translated():
    from app.i18n import translate_text
    import re
    ar = 'يوجد تاريخ مكتوب بصيغة شهر/يوم (مثل 04/13/2026). التواريخ في الملف يجب أن تكون يوم/شهر/سنة. صحّح الملف وارفعه من جديد، ولم يُحفظ شيء.'
    en = translate_text(ar, 'en'); zh = translate_text(ar, 'zh')
    assert en != ar and zh != ar and re.search('[\u0600-\u06ff]', en + zh) is None

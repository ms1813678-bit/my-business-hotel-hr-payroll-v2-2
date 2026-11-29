"""The leave/holiday notes (Mo, 29 Nov 2026 9:16:54) and the existing import-issue note are shown in pure Arabic, English and Chinese."""
import re

from app.main import _attendance_notes_display

AR = re.compile(r"[\u0600-\u06FF]"); ZHC = re.compile(r"[\u4e00-\u9fff]")


def test_holiday_note_is_localized():
    assert _attendance_notes_display("attendance_on_official_holiday", "ar") == "بصمة في يوم عطلة رسمية مسجّلة"
    assert _attendance_notes_display("attendance_on_official_holiday", "en") == "Punch on a registered official holiday"
    assert _attendance_notes_display("attendance_on_official_holiday", "zh") == "在已登记的法定假日有打卡"


def test_confirmed_leave_conflict_note_keeps_the_record_numbers_and_has_no_raw_token():
    token = "attendance_conflicts_with_confirmed_leave:records=12,15"
    ar, en, zh = (_attendance_notes_display(token, lang) for lang in ("ar", "en", "zh"))
    assert ar == "بصمة في يوم إجازة أو راحة مؤكدة مسجّلة، رقم السجل: 12,15"
    assert en == "Punch on a day with a registered confirmed leave or rest day, record no.: 12,15"
    assert zh == "在已登记的已确认休假或休息日有打卡，记录编号： 12,15"
    assert not AR.search(en) and not AR.search(zh) and "attendance_conflicts" not in ar + en + zh


def test_unresolved_import_note_is_localized_and_notes_join_with_semicolons():
    value = "attendance_conflicts_with_confirmed_leave:records=3; attendance_on_official_holiday; source_import_has_unresolved_issues"
    en = _attendance_notes_display(value, "en")
    assert en.split("; ")[1:] == ["Punch on a registered official holiday", "The import file still has unresolved issues"]
    assert not ZHC.search(en) and not AR.search(en)
    assert _attendance_notes_display("source_import_has_unresolved_issues", "zh") == "导入文件仍有未解决的问题"

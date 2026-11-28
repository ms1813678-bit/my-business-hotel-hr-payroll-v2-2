"""Matched-day label on the department/fingerprint comparison screen, display only
(rule text approved by Mo's WhatsApp "1" at 28 Nov 2026 18:36:45, after "3-1" at 18:35:10)."""
import re
from pathlib import Path

from app.i18n import EN, ZH

LABEL = "مؤكد بالمقارنة مع البصمة"
NOTE = "تحتاج مراجعة الوردية والاتجاه والمصدر"
HTML = (Path(__file__).resolve().parents[1] / "app" / "templates" / "leave_departments.html").read_text(encoding="utf-8")


def _review_cell():
    start = HTML.index("{% if day.unreadable %}<span>")
    return HTML[start:HTML.index("{% endif %}{% for issue in day.unreadable %}", start)]


def test_label_only_for_a_present_day_with_a_readable_punch_and_after_the_unreadable_branch():
    cell = _review_cell()
    assert cell.index("day.unreadable") < cell.index(LABEL)
    branch = re.search(r"\{% elif ([^%]*) %\}<span><strong>" + LABEL, cell).group(1)
    assert branch == "day.state=='presence_needs_shift_direction_review'"
    # the state itself exists only for code P with at least one readable punch on the date
    review = (Path(__file__).resolve().parents[1] / "app" / "department_fingerprint_review.py").read_text(encoding="utf-8")
    assert "elif item.code=='P':\n            state='presence_needs_shift_direction_review' if punches" in review


def test_shift_direction_note_stays_under_the_label():
    assert LABEL in _review_cell() and NOTE in _review_cell()
    assert _review_cell().index(LABEL) < _review_cell().rindex(NOTE)


def test_label_is_translated_whole_in_each_language_and_nothing_is_recorded():
    assert EN[LABEL] == "Confirmed by comparison with fingerprint"
    assert ZH[LABEL] == "已与指纹比对确认"
    wf = (Path(__file__).resolve().parents[1] / "app" / "department_fingerprint_workflow.py").read_text(encoding="utf-8")
    assert wf.count("'registration_allowed':False") == 2

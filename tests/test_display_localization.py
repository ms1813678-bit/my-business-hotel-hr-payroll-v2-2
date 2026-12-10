"""Items 47/48/50: upload picker labels, review-status and department display
localization, and visible day/month/year date examples."""
import re
from pathlib import Path

from app.audit_display import STATUS_LABELS_AR
from app.i18n import translate_html, translate_text


def test_ready_for_review_and_under_review_have_arabic_labels():
    assert STATUS_LABELS_AR["ready_for_review"] == "جاهزة للاعتماد"
    assert STATUS_LABELS_AR["under_review"] == "قيد المراجعة"


def test_review_status_labels_localize_to_en_and_zh():
    assert translate_text("جاهزة للاعتماد", "en") == "Ready for Approval"
    assert translate_text("جاهزة للاعتماد", "zh") == "待批准"
    assert translate_text("قيد المراجعة", "en") == "Under Review"
    assert translate_text("قيد المراجعة", "zh") == "审核中"


def test_upload_picker_labels_localize():
    rendered = translate_html(
        '<html lang="ar"><body><label class="file-picker-btn">اختر الملف</label>'
        '<span class="file-picker-name">لم يُختر ملف بعد</span></body></html>',
        "en",
    )
    assert "Choose File" in rendered
    assert "No file chosen yet" in rendered


def test_known_department_names_localize_display_only():
    assert translate_text("الاستقبال", "en") == "Reception"
    assert translate_text("الأمن", "en") == "Security"
    assert translate_text("التدبير المنزلي", "en") == "Housekeeping"
    assert translate_text("الاستقبال", "zh") == "前台"
    # Unknown custom names fall back to the stored name, never mutated.
    assert translate_text("قسم مخصص جديد", "en") == "قسم مخصص جديد"


def test_file_picker_widget_present_on_upload_pages():
    base = Path("app/templates/base.html").read_text(encoding="utf-8")
    assert "/static/file-picker.js" in base
    for page in ("attendance_import.html", "security_roster.html", "employees.html"):
        text = Path("app/templates", page).read_text(encoding="utf-8")
        assert "file-picker-input" in text and "اختر الملف" in text


def test_date_picker_shows_day_month_year_example_placeholder():
    js = Path("app/static/date-picker.js").read_text(encoding="utf-8")
    assert "25/10/2026" in js
    assert "DD/MM/YYYY" in js
    assert "PLACEHOLDER_TEXT" in js


# A stored timestamp printed raw is developer text: the departments page showed
# `2026-12-10T05:02:28+02:00` next to "open the review" until this gate, and the experience certificate printed
# `2023-03-01` inside a sentence while every other date on the program reads `01/03/2023`.
# A value inside a tag attribute (a date input's value/min, a link's query string) is machine-facing and stays raw:
# that is the shape the browser and the server both need, and formatting it there breaks the form.
_HELPER_KEY = re.compile(r"^field_hint\(")
_URL_VALUE = re.compile(r"\|\s*urlencode\b")
# Recorded exclusions, by kind, each with the reason it is not a date on a screen. The second test fails when a
# recorded exclusion stops occurring, so a dead exception cannot keep guarding itself.
_RECORDED_EXCLUSIONS = {
    "helper key": "field_hint('screen','field') returns a hint key, not a date",
    "url value": "a urlencode()d filter value is a query parameter, not text on a screen",
}


def _inside_tag_attribute(text, start):
    return text.rfind("<", 0, start) > text.rfind(">", 0, start)


def _raw_timestamp_prints():
    """Every `{{ ... }}` that prints a stored date or timestamp without a formatting filter, outside attributes."""
    found, used = [], set()
    templates = Path(__file__).resolve().parents[1] / "app" / "templates"
    for path in sorted(templates.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"\{\{(.+?)\}\}", text, re.S):
            expression = " ".join(match.group(1).split())
            if _URL_VALUE.search(expression):
                used.add("url value")
                continue
            if _HELPER_KEY.search(expression):
                used.add("helper key")
                continue
            if _inside_tag_attribute(text, match.start()):
                continue
            formatted = re.search(r"\|\s*(fmt_dt|fmt_d|fmt_m)\b|strftime", expression)
            if "isoformat()" in expression or (re.search(r"\b\w+_(at|date|dates)\b", expression) and not formatted):
                found.append((path.name, expression))
    return found, used


def test_no_template_prints_a_stored_date_or_timestamp_raw():
    unexpected = [f"{name}: {expression}" for name, expression in _raw_timestamp_prints()[0]]
    assert unexpected == [], "raw date or timestamp on a screen: " + "; ".join(unexpected)


def test_every_recorded_exclusion_still_occurs():
    used = _raw_timestamp_prints()[1]
    missing = sorted(set(_RECORDED_EXCLUSIONS) - used)
    assert missing == [], f"recorded exclusions that no longer occur: {missing}"

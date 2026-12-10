"""Items 47/48/50: upload picker labels, review-status and department display
localization, and visible day/month/year date examples."""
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
# `2026-12-10T05:02:28+02:00` next to "open the review" until this gate.
# No exception is needed today. A name that ends in `_after` or `_at` but holds something else is
# recorded here by file and expression with the reason it is not a timestamp; the second test below
# fails when a recorded exception stops occurring, so the list cannot rot.
_TIMESTAMP_EXCEPTIONS = {}


def _raw_timestamp_prints():
    """Every `{{ ... }}` that prints a stored `*_at` value without a formatting filter."""
    import re
    templates = Path(__file__).resolve().parents[1] / "app" / "templates"
    found = []
    for path in sorted(templates.glob("*.html")):
        for match in re.finditer(r"\{\{(.+?)\}\}", path.read_text(encoding="utf-8"), re.S):
            expression = " ".join(match.group(1).split())
            if not re.search(r"\b\w+_at\b", expression):
                continue
            if re.search(r"\|\s*(fmt_dt|fmt_d|fmt_m)\b|strftime", expression):
                continue
            found.append((path.name, expression))
    return found


def test_no_template_prints_a_stored_timestamp_raw():
    unexpected = [f"{name}: {expression}" for name, expression in _raw_timestamp_prints()
                  if (name, expression) not in _TIMESTAMP_EXCEPTIONS]
    assert unexpected == [], "raw timestamp on a screen: " + "; ".join(unexpected)


def test_every_recorded_timestamp_exception_still_occurs():
    raw = set(_raw_timestamp_prints())
    for key, reason in _TIMESTAMP_EXCEPTIONS.items():
        assert key in raw, f"recorded exception {key} ({reason}) no longer occurs; drop the exception"

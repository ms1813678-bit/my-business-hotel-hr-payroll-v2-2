"""Skeleton tests for the work-start receipt backend (template not supplied yet)."""
from __future__ import annotations

import pytest

from app.forms_receipt import (
    ReceiptTemplateMissing,
    WorkStartReceiptData,
    receipt_values,
    render_receipt_docx,
)

DUMMY = WorkStartReceiptData(
    date="2026-01-01",
    employee_name="موظف تجريبي",
    job_title="وظيفة تجريبية",
    national_id="00000000000000",
    start_date="2026-01-02",
)


def test_values_cover_all_fields():
    # employee_name_latin is the Chinese sheet's name (Main, 6 Dec 2026: the Arabic name printed there).
    # job_title_zh is the Chinese sheet's job title, so the Chinese sheet prints no Arabic title (Main, 7 Dec 2026,
    # batch 48 item AA: the job title is the field Mo asked to carry in both languages).
    assert set(receipt_values(DUMMY)) == {
        "date", "employee_name", "employee_name_latin", "job_title", "job_title_zh", "national_id", "start_date"}


def test_blank_field_rejected():
    with pytest.raises(ValueError, match="employee_name"):
        receipt_values(WorkStartReceiptData("2026-01-01", " ", "x", "0", "2026-01-02"))


def test_render_without_template_fails_clearly(tmp_path):
    with pytest.raises(ReceiptTemplateMissing):
        render_receipt_docx(DUMMY, tmp_path / "missing.docx")


# --- FORMS-3: an Arabic-only employee name never reaches the Chinese block (9 Dec 2026) -----------------------------

ARABIC_ONLY = WorkStartReceiptData(
    date="2026-01-01",
    employee_name="موظف عربي فقط",
    job_title="وظيفة عربية فقط",
    national_id="00000000000000",
    start_date="2026-01-02",
)
ARABIC = __import__("re").compile(r"[\u0600-\u06FF]")


def test_an_arabic_only_name_prints_a_dash_in_the_chinese_name():
    """The Chinese sheet carries the Latin name; a blank one used to fall back to the Arabic name and print Arabic
    letters on a Chinese page."""
    values = receipt_values(ARABIC_ONLY)
    assert values["employee_name_latin"] == "—"
    assert not ARABIC.search(values["employee_name_latin"])
    assert values["employee_name"] == "موظف عربي فقط", "the Arabic sheet keeps the Arabic name"


def test_the_chinese_receipt_block_prints_no_arabic():
    from app.forms_print import receipt_sheets

    ar, zh = receipt_sheets(ARABIC_ONLY)
    fields = dict(zh.fields)
    assert fields["员工姓名"] == "—"
    for label, value in zh.fields:
        assert not ARABIC.search(str(value)), f"{label} carries Arabic letters on the Chinese sheet"
    assert dict(ar.fields)["اسم الموظف"] == "موظف عربي فقط"

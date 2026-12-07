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

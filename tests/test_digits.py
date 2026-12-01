"""Digits are 0-9 on every screen and report, except the payroll vocabulary documents and the two forms Mo excluded
(the salary certificate and the clearance form), which keep the digits exactly as they were.
"""
import re

import pytest

from app.digits import western_digits
from app.main import DIGITS_UNCHANGED_PATHS
from app.reports import _pdf_cell, _pdf_cell_cjk, _write_sheet
from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

ARABIC_DIGITS = re.compile(r"[\u0660-\u0669\u06f0-\u06f9]")


def test_arabic_and_persian_digits_become_western():
    assert western_digits("١٢٣ ۴۵۶") == "123 456"
    assert western_digits(5) == 5


def test_report_cells_use_western_digits():
    assert "123" in _pdf_cell("١٢٣")
    assert "123" in _pdf_cell_cjk("١٢٣", "Helvetica")


def test_payroll_documents_keep_their_digits():
    assert "١٢٣" in _pdf_cell("١٢٣", western=False)


def test_workbook_sheets_use_western_digits_unless_excluded():
    from openpyxl import Workbook
    workbook = Workbook()
    workbook.remove(workbook.active)
    _write_sheet(workbook, "s", ["١٢٣"], [("٤٥٦",)])
    assert (workbook["s"]["A1"].value, workbook["s"]["A2"].value) == ("123", "456")
    kept = Workbook()
    kept.remove(kept.active)
    _write_sheet(kept, "s", ["١٢٣"], [("٤٥٦",)], western=False)
    assert kept["s"]["A1"].value == "١٢٣"


def test_the_excluded_screens_are_declared():
    assert DIGITS_UNCHANGED_PATHS == ("/forms/salary-certificate", "/forms/clearance")


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_no_arabic_digits_on_a_rendered_page(pgapp, lang):
    _login(pgapp)
    pgapp.cookies.set("my_hr_language", lang)
    page = pgapp.get("/employees")
    assert page.status_code == 200
    assert not ARABIC_DIGITS.search(page.text)

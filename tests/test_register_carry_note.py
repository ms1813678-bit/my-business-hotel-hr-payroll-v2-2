"""The register says in words what its carried column does to the net.

14 Dec 2026: the same 300 reads as "added back" on the source month and "taken off" on the next one, because the
carried-out column sits outside the deductions group while the carried-in column sits inside it. The sheet now prints
one sentence beside its own note, only when a carried column is on the page. No column, figure or order changes.
Synthetic data only.
"""
from datetime import datetime
from decimal import Decimal as D

import pytest

from app.payroll_register import TEXT, build_payroll_register_pdf, build_payroll_register_xlsx
from tests.test_payslip_advance_installments import db  # noqa: F401

NOW = datetime(2026, 12, 14, 12, 0, 0)


def _notes(session, run, language):
    from io import BytesIO

    from openpyxl import load_workbook

    book = load_workbook(BytesIO(build_payroll_register_xlsx(session, run, NOW, language=language)))
    return [str(cell.value) for row in book.active.iter_rows() for cell in row if cell.value]


@pytest.mark.parametrize("language,index", [("ar", 0), ("en", 1), ("zh", 2)])
def test_the_carried_column_comes_with_its_equation_in_the_page_language(db, language, index):  # noqa: F811
    session, _employee, run, item = db
    item.carried_out_amount = D(300)
    item.net_pay = D(5800)
    session.flush()
    assert TEXT["carry_note"][index] in _notes(session, run, language)


def test_a_month_with_no_carried_column_prints_no_such_note(db):  # noqa: F811
    session, _employee, run, _item = db
    assert TEXT["carry_note"][0] not in _notes(session, run, "ar")


def test_the_printed_sheet_still_builds_with_the_note_in_every_language(db):  # noqa: F811
    session, _employee, run, item = db
    item.carried_out_amount = D(300)
    item.net_pay = D(5800)
    session.flush()
    for language in ("ar", "en", "zh"):
        assert build_payroll_register_pdf(session, run, NOW, language=language)[:4] == b"%PDF"

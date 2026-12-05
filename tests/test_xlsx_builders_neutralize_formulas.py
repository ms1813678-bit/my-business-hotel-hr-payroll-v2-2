"""Names and positions can reach a workbook from a device push. The payslip, payroll register and employee card
workbooks store them as text, never as formulas (reviewer-3 finding on 578a32d). Synthetic data."""
import io
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.employee_card_pdf import build_employee_card_xlsx
from app.models import Employee, PayrollItem, PayrollRun
from app.payroll_register import build_payroll_register_xlsx
from app.payslip import build_payslip_xlsx
from tests.test_payslip import factory  # noqa: F401

HOSTILE = "=HYPERLINK(\"http://x.invalid\",\"a\")"


def formula_cells(payload: bytes):
    book = load_workbook(io.BytesIO(payload))
    return [c.coordinate for sheet in book.worksheets for row in sheet.iter_rows() for c in row if c.data_type == "f"]


def texts(payload: bytes):
    book = load_workbook(io.BytesIO(payload))
    return [str(c.value) for sheet in book.worksheets for row in sheet.iter_rows() for c in row if c.value is not None]


@pytest.fixture()
def hostile(factory):  # noqa: F811
    with factory() as db:
        employee = db.scalar(select(Employee))
        employee.full_name = HOSTILE
        employee.position = "=1+1"
        item = db.scalar(select(PayrollItem))
        item.employee_name_snapshot = HOSTILE
        item.position_snapshot = "@SUM(1)"
        db.commit()
    return factory


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_payslip_workbook_has_no_formula_cells(hostile, language):
    with hostile() as db:
        run, item = db.scalar(select(PayrollRun)), db.scalar(select(PayrollItem))
        payload = build_payslip_xlsx(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc), language=language)
    assert formula_cells(payload) == [] and any(HOSTILE in t for t in texts(payload))


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_register_workbook_has_no_formula_cells(hostile, language):
    with hostile() as db:
        payload = build_payroll_register_xlsx(db, db.scalar(select(PayrollRun)), datetime.now(timezone.utc), language=language)
    assert formula_cells(payload) == [] and any(HOSTILE in t for t in texts(payload))


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_employee_card_workbook_has_no_formula_cells(hostile, language):
    with hostile() as db:
        payload = build_employee_card_xlsx(db, db.scalar(select(Employee)), datetime.now(timezone.utc), language=language,
                                           include_payroll=True)
    assert formula_cells(payload) == [] and any(HOSTILE in t for t in texts(payload))

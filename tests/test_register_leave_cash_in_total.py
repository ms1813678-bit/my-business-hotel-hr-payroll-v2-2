"""The leave cash-out column adds into the register's own earnings total.

Moving the column into EARNING_COLUMNS left forty tests green, which is the point: nothing checked that the column the
page prints is inside the total the page prints (Main, 10 Dec 2026). This reads the workbook back and adds each row up,
so a column that prints outside the total fails here.
"""
import io
from datetime import datetime
from decimal import Decimal

from openpyxl import load_workbook

from app.payroll_register import EARNING_COLUMNS, build_payroll_register_xlsx
from tests.test_register_header_whole_words import _wide_register

CASH = "بدل رصيد الإجازات"
TOTAL_EARN = "إجمالي المستحقات"
TOTAL_DED = "إجمالي الخصومات"
NET = "صافي المستحق"


def _sheet():
    db, run = _wide_register()
    payload = build_payroll_register_xlsx(db, run, datetime(2026, 12, 10, 12, 0), language="ar")
    rows = [list(row) for row in load_workbook(io.BytesIO(payload)).worksheets[0].iter_rows(values_only=True)]
    header_at = next(i for i, row in enumerate(rows) if TOTAL_EARN in [str(c) for c in row])
    return rows, header_at, [str(c) for c in rows[header_at]]


def _employee_rows(rows, header_at):
    return [row for row in rows[header_at + 1:] if row and isinstance(row[0], str) and "·" in row[0]]


def test_the_cash_column_prints_inside_the_earnings_group():
    rows, header_at, header = _sheet()
    base = next(c[1] for c in EARNING_COLUMNS if c[0] == "base")
    assert CASH in header, "the register must print the leave cash-out column when an employee has one"
    assert header.index(base) < header.index(CASH) < header.index(TOTAL_EARN), \
        "the cash column belongs between the earnings and their total"


def test_every_employee_row_adds_up_with_the_cash_inside():
    rows, header_at, header = _sheet()
    earn_labels = [c[1] for c in EARNING_COLUMNS if c[1] in header]
    assert CASH in earn_labels
    employees = _employee_rows(rows, header_at)
    assert employees, "the register must print its employees"
    for row in employees:
        cells = dict(zip(header, row))
        printed = sum(Decimal(str(cells[label] or 0)) for label in earn_labels)
        assert printed == Decimal(str(cells[TOTAL_EARN])), \
            f"{row[0]}: the printed earnings cells do not reach the printed total"
        assert Decimal(str(cells[CASH] or 0)) > 0, "the fixture carries a cash-out, so the column cannot read zero"
        assert Decimal(str(cells[TOTAL_EARN])) - Decimal(str(cells[TOTAL_DED])) == Decimal(str(cells[NET])), \
            f"{row[0]}: the total does not reach the net through the deductions"

"""The monthly report's earnings include the leave cash-out, so its own total can reach the net it prints.

`_item_earnings` and the report row's `pay_allowances` both carry the cash. Removing it from either one alone left
seventy-three tests green (review, 10 Dec 2026), which means a report could print earnings below the net by the cash
amount and nothing noticed - the same defect as 8 December, one layer up. Synthetic data only.
"""
import re
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.models import PayrollItem
from app.report_builder import _item_deductions, _item_earnings
from tests.test_register_header_whole_words import _wide_register


def _items():
    db, run = _wide_register()
    items = list(db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)))
    assert items, "the fixture must produce payroll items"
    return items


def test_the_earnings_line_reaches_the_net_only_with_the_cash():
    for item in _items():
        cash = Decimal(str(item.leave_cash_amount or 0))
        assert cash > 0, "the fixture carries a cash-out, or this test proves nothing"
        earnings = _item_earnings(item)
        assert earnings - _item_deductions(item) == Decimal(str(item.net_pay)), \
            f"{item.employee_code_snapshot}: the report's earnings minus its deductions do not reach the stored net"
        # The cash is inside the earnings, not beside them: without it the line falls short of the net by exactly it.
        assert earnings - cash - _item_deductions(item) == Decimal(str(item.net_pay)) - cash


def test_the_report_row_total_keeps_the_cash_inside_the_earnings():
    """The row total is built inside a nested function no test can call, so its cash term is pinned here.

    `pay_allowances` is the report's earnings column: base is printed beside it, and the net is computed from the two.
    A term deleted from that expression is what this fails on; it goes away when the row builder is extracted.
    """
    source = Path(__file__).resolve().parent.parent / "app" / "report_builder.py"
    text = source.read_text(encoding="utf-8")
    block = re.search(r'row\["pay_allowances"\] = sum\((.*?)\n        \)', text, re.S)
    assert block, "the report's earnings row total changed shape; update this pin with it"
    assert "(item.leave_cash_amount or 0)" in block.group(1), \
        "the report's earnings total dropped the leave cash-out, so the printed total cannot reach the net"

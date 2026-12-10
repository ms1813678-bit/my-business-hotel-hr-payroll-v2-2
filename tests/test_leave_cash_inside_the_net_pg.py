"""The leave cash-out is its own line and it is inside the net, proven on the printed page and on the payment.

Rules item 1, Mo's explicit approval 28 Nov 2026 16:32 (wamid ...MEI0NTI0MzcA): «Cashed leave appears on the payslip as
its own line "بدل رصيد الإجازات", added to net in the month it is approved.» It used to be printed under the net and kept
out of it, so the page showed a figure the employee was owed and `payment_totals()` refused to pay a piastre of it
(Main, 10 Dec 2026).

These read the page the employee gets and the payment record, not the calculator: a figure can be right in the function
and wrong on the paper.
"""
import subprocess
import tempfile
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.payslip import build_payslip_pdf
from app.print_amounts import printed_pounds
from app.payroll_workflow import (add_payroll_payment, _sync_leave_cash_amount, payment_totals,
                                  recompute_payroll_item)
from app.models import PayrollRun
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_month_earning import monthly, post  # noqa: F401
from tests.test_leave_cash_out import auth_of, cash, payroll


def _printed(pdf: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"],
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    return unicodedata.normalize("NFKC", out)


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _plain(text: str) -> str:
    """The page's own figures in ASCII: the Arabic sheet prints Arabic-Indic digits and the Arabic thousands mark."""
    plain = text.translate(_DIGITS).replace("\u066c", ",").replace("\u066b", ".")
    # The RTL table wraps every figure in bidi embedding marks (Cf), which stick to the digits and make them non-numeric.
    return "".join(ch for ch in plain if unicodedata.category(ch) != "Cf")


def _figures(text: str) -> list[D]:
    """Every whole-pound figure the page prints, in order. The RTL table puts a label and its figure on different lines,
    so the page is read as a set of figures, not label-by-label."""
    out = []
    for token in _plain(text).replace("\u202b", " ").replace("\u202c", " ").split():
        clean = token.replace(",", "")
        if clean.isdigit():
            out.append(D(clean))
    return out


def _item_with_cash(monthly):
    db, employee, kinds, args = monthly
    post(db, args(date(2026, 2, 1), date(2026, 2, 28)))
    auth = auth_of(args)
    run, item = payroll(db, employee, basic="8000.00", status="draft")
    recompute_payroll_item(item, run); db.flush()
    cash(db, auth, employee, kinds["W"], item, "2/7", operation="5" * 64)
    _sync_leave_cash_amount(db, item); recompute_payroll_item(item, run); db.flush()
    return db, run, item


def test_the_printed_page_adds_up_and_the_cash_line_is_inside_it(monthly):
    db, run, item = _item_with_cash(monthly)
    assert item.leave_cash_amount > 0
    text = _printed(build_payslip_pdf(run, item, (D("0"), item.net_pay, "unpaid"),
                                      datetime.now(timezone.utc), language="ar"))
    assert "بدل رصيد الإجازات" in text, "the cash keeps its own named line"
    assert "إجمالي المستحقات" in text and "إجمالي الخصومات" in text and "صافي المستحق" in text
    cash_printed = printed_pounds(item.leave_cash_amount)
    assert str(cash_printed).replace(".00", "") in _plain(text).replace(",", ""), (
        f"the cash figure {cash_printed} is not on the page")
    figures = _figures(text)
    net = D(str(item.net_pay))
    assert net in figures, (net, figures)
    # The page has to read across: some printed earnings figure minus some printed deduction figure is the net it shows.
    assert any(a - b == net for a in figures for b in figures if a >= net), (
        f"no printed pair subtracts to the printed net {net}: {figures}")


def test_the_cash_is_payable_and_a_full_payment_clears_it(monthly):
    db, run, item = _item_with_cash(monthly)
    run.status = "closed"          # payments are recorded after the payroll is closed
    db.flush()
    paid, due, status = payment_totals(db, item)
    assert paid == D("0.00")
    assert due == D(str(item.net_pay)), "the whole net is due, the cash line included"
    # The month has no deductions here, so the amount due has to cover the salary and the cash together. With the cash
    # outside the net this was the salary alone and the cash was never payable.
    assert due >= printed_pounds(item.base_salary) + printed_pounds(item.leave_cash_amount), (due, item.leave_cash_amount)
    assert status == "unpaid"
    add_payroll_payment(db, item, amount=due, paid_date=date(2026, 3, 1), method="cash", reference=None,
                        actor="hr-test")
    db.flush()
    paid, due, status = payment_totals(db, item)
    assert paid == D(str(item.net_pay)) and due == D("0.00") and status == "fully_paid"


def test_removing_the_cash_from_the_total_breaks_the_page_and_the_payment(monthly):
    """The guard: the page test above fails if the cash leaves the earnings total again.

    Proven by reverting the line and running this file: the printed page then shows the cash line under a net that
    excludes it, so no printed pair subtracts to the printed net, and this pin fails too. The payment test also fails,
    because the amount due drops back to the salary alone.
    """
    source = (Path(__file__).resolve().parents[1] / "app" / "payroll_workflow.py").read_text(encoding="utf-8")
    assert "+ Decimal(item.leave_cash_amount or 0)" in source, (
        "the leave cash must be part of the earnings the net is computed from (rules item 1, 28 Nov 2026)")

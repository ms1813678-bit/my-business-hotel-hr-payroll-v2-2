"""The net that is stored at approval is the net the paper shows, in whole pounds, and the gap is visible.

Main, 10 Dec 2026: record the paid whole pounds, and show the rounding gap as a figure instead of leaving it in a
half pound nobody was paid.
"""
import re
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import PayrollItem, PayrollRun
from app.payslip import build_payslip_pdf
from app.payroll_workflow import recompute_payroll_item
from app.print_amounts import printed_pounds
from tests.test_payslip import factory, load_run_item  # noqa: F401,F811  (fixtures reused from the payslip module)

pytestmark = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="pdftotext is needed to read the printed payslip back"
)


def _printed_text(pdf: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    return unicodedata.normalize("NFKC", out)


def test_the_stored_net_is_whole_pounds_and_the_paper_reaches_it(factory):
    """Two earnings lines that each carry 40 piastres: the arithmetic net is 6,100.80 and the paper shows 6,101.

    Main, 10 Dec 2026: record the paid whole pounds at approval, and let the printed page reach the stored figure.
    The payslip builder refuses a page whose lines cannot reach the stored net, so a build that returns a PDF is
    itself the proof that the paper adds up to the figure the item stores.
    """
    with factory() as db:
        run = db.scalar(select(PayrollRun))
        item = db.scalar(select(PayrollItem))
        item.salary_basis = Decimal("6000.40")
        item.base_salary = Decimal("6000.40")
        item.attendance_bonus = Decimal("100.40")
        item.overtime_hours = Decimal("0")
        item.overtime_amount = Decimal("0")
        item.absence_days = Decimal("0")
        item.absence_days_manual = True
        item.absence_deduction = Decimal("0")
        item.insurance_share = Decimal("0")
        db.flush()
        recompute_payroll_item(item, run)
        arithmetic = Decimal("6000.40") + Decimal("100.40")
        # The stored net is the whole pound actually paid, and it is the figure the arithmetic rounds to.
        assert Decimal(item.net_pay) == printed_pounds(arithmetic) == Decimal("6101")
        assert Decimal(item.net_pay) == Decimal(item.net_pay).to_integral_value()
        pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                                datetime.now(timezone.utc), language="ar")
    text = _printed_text(pdf)
    # pdftotext keeps the bidi control characters of a right-to-left row, so the figure is matched across them.
    assert re.search(r"6[,.\s\u202a-\u202e]*101", text), text


def test_a_gap_bigger_than_rounding_refuses_instead_of_printing(factory):
    """Only a whole-pound rounding difference is absorbed; a real disagreement never reaches an employee's hand."""
    from app.payslip import PayslipDoesNotAddUpError

    with factory() as db:
        run = db.scalar(select(PayrollRun))
        item = db.scalar(select(PayrollItem))
        item.net_pay = Decimal("7000")  # a stored net the lines cannot reach
        db.flush()
        with pytest.raises(PayslipDoesNotAddUpError):
            build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                              datetime.now(timezone.utc), language="ar")

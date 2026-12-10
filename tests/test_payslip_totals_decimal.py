"""Printed payslip money: whole pounds, and every printed total equals its printed lines.

Mo, 5 Dec 2026 through Main: amounts print as whole numbers ("احبها كده 0123456789"). Each line is
rounded to the nearest pound first and the total is the sum of those printed lines; the arithmetic
behind the figures keeps its decimals.
"""
from datetime import datetime, timezone
from decimal import Decimal

from app.print_amounts import fmt_pounds, printed_pounds, printed_total
from tests.test_payslip import factory, load_run_item  # noqa: F401


def test_each_line_rounds_first_and_the_total_adds_the_rounded_lines():
    assert printed_pounds(Decimal("0.49")) == 0
    assert printed_pounds(Decimal("0.50")) == 1          # halves round up
    assert printed_pounds(Decimal("22000.00")) == 22000
    # Two lines of 0.60 print as 1 each, so the total prints 2, not 1.20 rounded to 1.
    assert printed_total([Decimal("0.60"), Decimal("0.60")]) == 2
    assert printed_total([Decimal("0.49"), Decimal("0.49")]) == 0


def test_the_printed_text_carries_no_piastres():
    assert fmt_pounds(Decimal("22000.00")) == "22,000"
    assert fmt_pounds(Decimal("1234.51")) == "1,235"
    assert fmt_pounds(None) == "—"


def test_payslip_totals_add_up_to_the_printed_lines(factory, monkeypatch):
    import app.payslip as payslip
    run, item = load_run_item(factory)
    for name in ("absence_deduction", "lateness_deduction", "insurance_share", "advance_deduction",
                 "staff_sanction_amount", "carried_in_deduction"):
        setattr(item, name, Decimal("0"))
    item.overtime_amount = Decimal("0.60")
    item.other_deductions = Decimal("0.60")
    item.taxes = Decimal("0.60")
    # The app stores the net as printed_pounds(gross - deductions); a fixture that sets the lines and keeps an older
    # net is exactly the disagreement the payslip now refuses to print (Main, 10 Dec 2026).
    from app.payroll_workflow import recompute_payroll_item

    item.absence_days = Decimal("0")   # no day rows to price: the test is about the printed lines
    recompute_payroll_item(item, run)
    printed = []
    real = payslip.fmt_pounds
    monkeypatch.setattr(payslip, "fmt_pounds", lambda v: (printed.append(real(v)), real(v))[1])
    payslip.build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc))
    assert "1" in printed        # a 0.60 line prints as one pound
    assert "2" in printed        # the two 0.60 deduction lines print as 2, not 1.20 -> 1
    assert "6,301" in printed    # 6,000 + 300 + 1: the gross is the sum of the printed lines
    assert not [text for text in printed if "." in text]


def test_a_rounding_pound_prints_as_its_own_line_so_the_page_adds_up(factory, monkeypatch):
    """Mo, 7 Dec 2026 through Main: the printed rows add up to the printed net, and the net stays the stored amount."""
    import app.payslip as payslip
    run, item = load_run_item(factory)
    for name in ("overtime_amount", "absence_deduction", "insurance_share", "lateness_deduction",
                 "advance_deduction", "staff_sanction_amount", "carried_in_deduction", "other_deductions", "taxes"):
        setattr(item, name, Decimal("0"))
    # Three 0.40 lines print as three dashes, so the printed earnings read 6,000 while the stored net prints 6,001.
    item.attendance_bonus = item.performance_bonus = item.occupancy_bonus = Decimal("0.40")
    item.net_pay = Decimal("6001.20")
    printed, labels = [], []
    real_fmt, real_L = payslip.fmt_pounds, payslip._L
    monkeypatch.setattr(payslip, "fmt_pounds", lambda v: (printed.append(real_fmt(v)), real_fmt(v))[1])
    monkeypatch.setattr(payslip, "_L", lambda text, language: (labels.append(text), real_L(text, language))[1])
    payslip.build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc))
    assert "فرق التقريب" in labels        # the one pound of rounding prints as its own line
    assert printed.count("6,001") >= 2    # the earnings total and the net both read 6,001


def test_a_larger_gap_refuses_the_payslip_instead_of_printing_it(factory, monkeypatch):
    """Main, 10 Dec 2026: a gap past the rounding allowance is a record that needs recomputation, not a page to print.

    The rule replaces the earlier one (Main, 7 Dec 2026 12:19) that printed the page and left the disagreement visible
    with no line: a wrong page in an employee's hand cannot be taken back, an error message to HR is fixed in a minute.
    """
    import pytest

    import app.payslip as payslip
    run, item = load_run_item(factory)
    item.taxes = Decimal("500.00")   # the stored net was never recomputed for it: a 500 pound disagreement
    with pytest.raises(payslip.PayslipDoesNotAddUpError) as refusal:
        payslip.build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc))
    assert refusal.value.gap == Decimal("500")     # the figures travel on the error so the screen can word them
    assert refusal.value.net < refusal.value.gross


def test_the_rounding_line_wording_is_approved_in_three_languages():
    from app.report_builder import _L_single
    assert _L_single("فرق التقريب", "en") == "Rounding difference"
    assert _L_single("فرق التقريب", "zh") == "舍入差额"
    assert _L_single("فرق التقريب", "ar") == "فرق التقريب"


def _sheet_rows(payload):
    from io import BytesIO

    from openpyxl import load_workbook

    return [list(row) for row in load_workbook(BytesIO(payload)).active.iter_rows(values_only=True)]


def _value_after(rows, label):
    for row in rows:
        if row and row[0] == label:
            return row[1] if len(row) > 1 else None
    raise AssertionError(f"no row labelled {label!r}: {[r[0] for r in rows if r and r[0]]}")


def _pdf_text(payload):
    import os
    import shutil
    import subprocess
    import tempfile

    import pytest
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is not available here")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(payload)
        path = handle.name
    try:
        return subprocess.run(["pdftotext", path, "-"], capture_output=True, text=True, encoding="utf-8").stdout
    finally:
        os.unlink(path)


def test_the_sheet_prints_the_same_net_remaining_and_words_as_the_page(factory):
    """reviewer3, 8 Dec 2026: the sheet carried the raw net under a whole-pound format, so it read 6,501 while the
    words said "and fifty piastres" and Remaining read 6,500.5. The page printed 6,501 throughout."""
    import app.payslip as payslip
    run, item = load_run_item(factory)
    for name in ("attendance_bonus", "performance_bonus", "occupancy_bonus", "other_bonus", "overtime_amount",
                 "staff_reward_amount", "leave_cash_amount", "absence_deduction", "lateness_deduction",
                 "insurance_share", "advance_deduction", "staff_sanction_amount", "carried_in_deduction",
                 "other_deductions", "taxes"):
        setattr(item, name, Decimal("0"))
    item.base_salary = Decimal("6501")
    item.net_pay = Decimal("6500.50")
    payments = (Decimal("0"), Decimal("6500.50"), "unpaid")

    rows = _sheet_rows(payslip.build_payslip_xlsx(run, item, payments, datetime.now(timezone.utc), language="ar"))
    assert _value_after(rows, "إجمالي المستحقات") == 6501
    assert _value_after(rows, "صافي المستحق") == 6501
    assert _value_after(rows, "المتبقي") == 6501
    words = next(row[0] for row in rows if row and isinstance(row[0], str) and row[0].startswith("فقط"))
    assert "قرش" not in words, words          # no piastres in the words
    assert "واحد" in words, words              # the words say 6,501, as the page does

    page = _pdf_text(payslip.build_payslip_pdf(run, item, payments, datetime.now(timezone.utc), language="ar"))
    assert page.count("6,501") >= 2           # the page prints the same net, and it adds up


def test_a_non_finite_amount_is_refused_by_name_not_by_decimal():
    """reviewer3 M10, 9 Dec 2026: NaN and infinity reached quantize and came back as an InvalidOperation from inside
    decimal, which is not a rejection any page can report."""
    import pytest
    for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"), "abc", None):
        with pytest.raises(ValueError, match="printed_pounds"):
            printed_pounds(bad)
    assert printed_pounds(Decimal("12.50")) == 13

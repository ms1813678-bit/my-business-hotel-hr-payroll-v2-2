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


def test_the_rounding_line_does_not_absorb_a_larger_gap(factory, monkeypatch):
    """Main, 7 Dec 2026 12:19: a real disagreement between the stored net and the lines stays visible."""
    import app.payslip as payslip
    run, item = load_run_item(factory)
    item.taxes = Decimal("500.00")   # the stored net was never recomputed for it: a 500 pound disagreement
    labels = []
    real_L = payslip._L
    monkeypatch.setattr(payslip, "_L", lambda text, language: (labels.append(text), real_L(text, language))[1])
    payslip.build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc))
    assert "فرق التقريب" not in labels


def test_the_rounding_line_wording_is_approved_in_three_languages():
    from app.report_builder import _L_single
    assert _L_single("فرق التقريب", "en") == "Rounding difference"
    assert _L_single("فرق التقريب", "zh") == "舍入差额"
    assert _L_single("فرق التقريب", "ar") == "فرق التقريب"

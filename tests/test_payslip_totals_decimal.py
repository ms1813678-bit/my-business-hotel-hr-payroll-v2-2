"""Payslip totals are exact Decimal sums."""
from datetime import datetime, timezone
from decimal import Decimal

from tests.test_payslip import factory, load_run_item  # noqa: F401


def test_totals_are_exact_decimal_sums(factory, monkeypatch):
    import app.payslip as payslip
    run, item = load_run_item(factory)
    for name in ("absence_deduction", "lateness_deduction", "insurance_share", "advance_deduction",
                 "staff_sanction_amount", "carried_in_deduction"):
        setattr(item, name, Decimal("0"))
    item.overtime_amount = Decimal("0.10")
    item.other_deductions = Decimal("0.10")
    item.taxes = Decimal("0.20")
    seen = []
    real = payslip._fmt_number
    monkeypatch.setattr(payslip, "_fmt_number", lambda v: (seen.append(v), real(v))[1])
    payslip.build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc))
    assert Decimal("0.30") in [v for v in seen if isinstance(v, Decimal)]   # deductions 0.10 + 0.20, exact

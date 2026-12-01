"""Debt amounts round half up, like payroll_math (not banker's rounding)."""
from decimal import Decimal

from app.employee_debts import _money
from app.payroll_math import money as payroll_money


def test_debt_money_rounds_half_up_like_payroll():
    for raw in ("0.125", "0.135", "2.675", "10.005", "1.115"):
        assert _money(raw) == payroll_money(Decimal(raw))
    assert _money("0.125") == Decimal("0.13") and _money("10.005") == Decimal("10.01")

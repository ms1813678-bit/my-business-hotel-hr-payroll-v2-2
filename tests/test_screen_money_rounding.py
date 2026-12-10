"""Screens round money the way the ledger does: half up, never half to even (DISP-1, Main 9 Dec 2026).

`format(Decimal, '.2f')` rounds half to even, so a stored 12.13 overtime figure showed on screen as 12.12 and a
stored 0.01 showed as 0.00. The two page filters and the shared money filter now go through app.payroll_math.money.
"""
from decimal import Decimal

import pytest


def test_the_shared_money_filter_rounds_half_up():
    from app.main import _fmt_money

    assert _fmt_money(Decimal("12.125")) == "12.13"
    assert _fmt_money(Decimal("0.005")) == "0.01"
    assert _fmt_money(Decimal("1234.5")) == "1,234.50"
    assert _fmt_money(None) == "—"


class _Templates:
    """Just enough of the template environment for the routers to register their filters."""

    class env:  # noqa: N801 - the attribute the routers use
        filters: dict = {}
        globals: dict = {}


def _filter(register, name):
    templates = _Templates()
    templates.env.filters = {}
    templates.env.globals = {}
    register(templates)
    return templates.env.filters[name]


@pytest.mark.parametrize("raw, shown", [("12.125", "12.13"), ("0.005", "0.01"), ("200", "200.00")])
def test_the_overtime_day_screen_rounds_half_up(raw, shown):
    from app.overtime_day_routes import overtime_day_router

    assert _filter(overtime_day_router, "daily_ot_display")(Decimal(raw)) == shown


@pytest.mark.parametrize("raw, shown", [("12.125", "12.13"), ("0.005", "0.01")])
def test_the_pay_basis_preview_rounds_half_up(raw, shown):
    from app.pay_basis_routes import pay_basis_router

    assert _filter(pay_basis_router, "pay_preview_amount")(Decimal(raw)) == shown

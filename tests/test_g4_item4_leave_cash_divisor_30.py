"""Mo, 29 Nov 2026 9:10:49 AM, "1" (native reply to the question: 1 = keep dividing by 30 as it is, 2 = actual month days):
the leave-cash day rate is always basic / 30, in every month, February included. Pinning test; no code changed."""
from decimal import Decimal as D

import pytest

from app.leave_cash_math import calculate_leave_cash


@pytest.mark.parametrize("days,expected", [(6, "1000.00"), (1, "166.67"), (30, "5000.00"), ("0.5", "83.33")])
def test_the_day_rate_is_basic_over_30(days, expected):
    assert calculate_leave_cash(days=D(str(days)), basic_salary=D("5000")).cash_egp == D(expected)


def test_the_function_has_no_month_input_so_february_cannot_change_the_rate():
    import inspect
    assert set(inspect.signature(calculate_leave_cash).parameters) == {"days", "basic_salary"}
    # 5000 / 28 * 6 = 1071.43 would be the actual-days answer; it must never be the result.
    assert calculate_leave_cash(days=D(6), basic_salary=D("5000")).cash_egp != D("1071.43")

"""Edge and metamorphic tests for app.payroll_math (Task A)."""
import math
from datetime import date
from decimal import Decimal

import pytest

from app.payroll_math import (
    absence_deduction,
    hourly_rate,
    money,
    overtime_hourly_rate,
    prorated_new_hire_salary,
)

D = Decimal

def test_money_half_up_at_exact_half_cent_rounds_away_from_zero():
    assert money(D("1.005")) == D("1.01")
    assert money(D("-1.005")) == D("-1.01")

def test_money_below_half_cent_stays_put_in_both_directions():
    assert money(D("1.004")) == D("1.00")
    assert money(D("-1.004")) == D("-1.00")

def test_hourly_rate_rejects_negative_salary_and_nonpositive_hours():
    with pytest.raises(ValueError):
        hourly_rate(D("-1"), D("8"))
    with pytest.raises(ValueError):
        hourly_rate(D("9000"), D("0"))
    with pytest.raises(ValueError):
        hourly_rate(D("9000"), D("-8"))

@pytest.mark.parametrize("bad", [9000, float("nan"), float("inf")])
def test_ot_rate_rejects_non_decimal_or_non_finite_salary(bad):
    with pytest.raises(ValueError):
        overtime_hourly_rate(bad, D("8"))

def test_ot_rate_rejects_non_finite_hours():
    with pytest.raises(ValueError):
        overtime_hourly_rate(D("9000"), float("nan"))
    with pytest.raises(ValueError):
        overtime_hourly_rate(D("9000"), math.inf)

def test_ot_rate_rejects_negative_salary_and_zero_hours():
    with pytest.raises(ValueError):
        overtime_hourly_rate(D("-1"), D("8"))
    with pytest.raises(ValueError):
        overtime_hourly_rate(D("9000"), D("0"))

def test_absence_leap_february_full_month_equals_salary():
    assert absence_deduction(D("2900"), 2024, 2, 29) == D("2900.00")

def test_absence_non_leap_february_one_day():
    # 2900 / 28 = 103.571... -> 103.57
    assert absence_deduction(D("2900"), 2025, 2, 1) == D("103.57")

def test_absence_days_equal_month_length_equals_full_salary():
    assert absence_deduction(D("9000"), 2026, 1, 31) == D("9000.00")

@pytest.mark.parametrize("days", [31, -1])
def test_absence_rejects_days_beyond_or_below_month_length(days):
    with pytest.raises(ValueError):
        absence_deduction(D("9000"), 2026, 4, days)  # April has 30 days

def test_new_hire_on_day_one_equals_full_salary():
    assert prorated_new_hire_salary(D("9000"), date(2026, 1, 1)) == D("9000.00")

def test_new_hire_on_last_day_equals_one_day():
    # 9000 / 31 = 290.322... -> 290.32
    assert prorated_new_hire_salary(D("9000"), date(2026, 1, 31)) == D("290.32")

def test_doubling_salary_doubles_outputs_within_one_cent():
    functions = [
        lambda s: hourly_rate(s, D("8")),
        lambda s: absence_deduction(s, 2026, 2, 3),
        lambda s: prorated_new_hire_salary(s, date(2026, 2, 10)),
    ]
    for fn in functions:
        assert abs(fn(D("9000")) * 2 - fn(D("18000"))) <= D("0.01")

def test_overtime_rate_is_linear_in_basic_salary():
    base = overtime_hourly_rate(D("6000"), D("8"))
    bumped = overtime_hourly_rate(D("6000") + D("800"), D("8"))
    assert base + D("800") / (D(30) * D(8)) == bumped


def test_the_hourly_rate_refuses_a_figure_that_is_not_finite():
    """`basic_salary < 0 or daily_hours <= 0` is False for NaN, so the rate came back NaN and travelled on as money.
    overtime_hourly_rate already refused it; the plain rate did not (review, 16 Dec 2026)."""
    import pytest

    from app.payroll_math import hourly_rate

    for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
        with pytest.raises(ValueError):
            hourly_rate(bad, Decimal("8"))
        with pytest.raises(ValueError):
            hourly_rate(Decimal("6000"), bad)
    with pytest.raises(ValueError):
        hourly_rate("not a figure", Decimal("8"))
    # The figures are converted first, so numeric text is accepted exactly as a Decimal is.
    assert hourly_rate(Decimal("6000"), Decimal("8")) == Decimal("25")
    assert hourly_rate("6000", "8") == Decimal("25")

from datetime import date
from decimal import Decimal

from app.payroll_math import (
    absence_deduction,
    hourly_rate,
    prorated_new_hire_salary,
)


def test_hourly_rate_uses_daily_hours_times_30():
    assert hourly_rate(Decimal("9000"), Decimal("8")) == Decimal("37.5")


def test_absence_uses_actual_calendar_month_length():
    assert absence_deduction(Decimal("9000"), 2026, 2, 1) == Decimal("321.43")


def test_new_hire_salary_includes_hire_date():
    assert prorated_new_hire_salary(Decimal("9000"), date(2026, 2, 28)) == Decimal("321.43")


def test_overtime_basis_is_basic_only():
    """Mo, 29 Nov 2026 9:06:51 AM, "1" (native reply to "1 = الأساسي بس زي باقي الحاجات"): overtime is on BASIC ONLY."""
    import pytest
    from app.payroll_math import overtime_hourly_rate
    assert overtime_hourly_rate(Decimal('6000'), Decimal('8')) == Decimal('25')
    assert overtime_hourly_rate(Decimal('6000'), Decimal('9')) * 9 == Decimal('200')
    assert overtime_hourly_rate(Decimal('5000'), Decimal('8')) == Decimal('5000') / 240  # 20.8333..., not 25 (basic 5000 + bonus 1000)
    with pytest.raises(TypeError):  # a bonus can no longer be passed in by mistake
        overtime_hourly_rate(Decimal('5000'), Decimal('1000'), Decimal('8'))
    # Lateness retains its existing basic-only rule.
    assert hourly_rate(Decimal('6000'), Decimal('8')) == Decimal('25')


def test_overtime_multiplies_before_rounding_and_keeps_the_half_piastre():
    """ORDER-1: the hourly rate was cut to 28 digits before the multiply, so 3002 basic over an 8 divisor for 3 hours
    printed 37.52 for an exact 37.525. This case pinned 37.52; it pins 37.53 now."""
    from app.payroll_math import overtime_amount
    assert overtime_amount(Decimal("3002"), Decimal("3"), Decimal("8")) == Decimal("37.53")


def test_absence_multiplies_before_rounding_and_keeps_the_half_piastre():
    """ORDER-1: 1005 basic over February's 28 days for 24.5 days is exactly 879.375. Dividing first landed a hair
    under the half piastre. This case pinned 879.37; it pins 879.38 now."""
    assert absence_deduction(Decimal("1005"), 2026, 2, Decimal("24.5")) == Decimal("879.38")

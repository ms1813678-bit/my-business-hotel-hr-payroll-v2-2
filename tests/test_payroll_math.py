import pytest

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


def test_money_reads_a_number_given_as_text_and_refuses_anything_else_in_words():
    """money("1200") raised AttributeError, so a page answered with a server error instead of a refusal (16 Dec 2026)."""
    from app.payroll_math import money

    assert money("1200") == Decimal("1200.00")
    assert money(1200) == Decimal("1200.00")
    assert money(Decimal("1200.005")) == Decimal("1200.01")
    with pytest.raises(ValueError, match='money_value_is_not_a_number'):
        money("not a number")
    # NaN quantized to NaN and travelled into the ledger as money; Infinity raised a raw InvalidOperation instead of a
    # refusal. Neither is a figure the owner can have meant (16 Dec 2026).
    for figure in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity"), "NaN"):
        with pytest.raises(ValueError, match='money_value_is_not_a_number'):
            money(figure)


def test_a_figure_with_no_number_in_it_prints_the_missing_figure_dash():
    """The page shows the dash, never the word NaN, and a real figure still prints with separators."""
    from app.payroll_math import money_text

    assert money_text(Decimal("NaN")) == "\u2014"
    assert money_text(Decimal("Infinity")) == "\u2014"
    assert money_text(Decimal("1200")) == "1,200.00"

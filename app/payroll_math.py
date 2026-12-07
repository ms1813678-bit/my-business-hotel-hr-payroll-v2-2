from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def hourly_rate(basic_salary: Decimal, daily_hours: Decimal) -> Decimal:
    if basic_salary < 0 or daily_hours <= 0:
        raise ValueError("Salary must be non-negative and daily hours must be positive.")
    return basic_salary / (daily_hours * Decimal(30))


def overtime_hourly_rate(basic_salary: Decimal, daily_hours: Decimal) -> Decimal:
    """Overtime hourly rate on BASIC ONLY (Mo, 29 Nov 2026 9:06:51 AM, "1" as a native reply to the 9:05:58 question
    "1 = الأساسي بس زي باقي الحاجات"). No bonus of any kind is in the base. The divisor (30 days x daily hours) is unchanged.

    Does not approve hours or replace same-day attendance review. The explicit
    existing rate divisor is not a shift schedule or an inferred daily award.
    """
    values = (basic_salary, daily_hours)
    if any(not isinstance(v, Decimal) or not v.is_finite() for v in values):
        raise ValueError("Finite Decimal overtime rate values required.")
    if basic_salary < 0 or daily_hours <= 0:
        raise ValueError("Nonnegative overtime basis and positive divisor required.")
    return basic_salary / (Decimal(30) * daily_hours)


def absence_deduction(
    basic_salary: Decimal, year: int, month: int, absence_days: Decimal
) -> Decimal:
    """Absence is charged by the month's actual days, not by 30; the hourly rate keeps the 30-day divisor.

    Both are recorded decisions, so this maths is not to be changed (reviewer3 PAYROLL-3, withdrawn 7 Dec 2026 through
    Main). The month's real day count is what the deduction divides by; the 30 divisor belongs to
    overtime_hourly_rate above and stays there.
    """
    days_in_month = monthrange(year, month)[1]
    if basic_salary < 0 or absence_days < 0 or absence_days > days_in_month:
        raise ValueError("Invalid salary or absence days.")
    return money(basic_salary / Decimal(days_in_month) * Decimal(absence_days))


def prorated_new_hire_salary(basic_salary: Decimal, hire_date: date) -> Decimal:
    days_in_month = monthrange(hire_date.year, hire_date.month)[1]
    payable_days = days_in_month - hire_date.day + 1
    if basic_salary < 0:
        raise ValueError("Salary cannot be negative.")
    return money(basic_salary / Decimal(days_in_month) * Decimal(payable_days))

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


def lateness_deduction(
    basic_salary: Decimal,
    daily_hours: Decimal,
    late_minutes: int = 0,
    early_minutes: int = 0,
    late_grace_minutes: int = 10,
    early_grace_minutes: int = 5,
) -> Decimal:
    if min(late_minutes, early_minutes, late_grace_minutes, early_grace_minutes) < 0:
        raise ValueError("Minutes cannot be negative.")
    chargeable = max(0, late_minutes - late_grace_minutes)
    chargeable += max(0, early_minutes - early_grace_minutes)
    hours = Decimal(chargeable) / Decimal(60)
    return money(hourly_rate(basic_salary, daily_hours) * hours)


def absence_deduction(
    basic_salary: Decimal, year: int, month: int, absence_days: Decimal
) -> Decimal:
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

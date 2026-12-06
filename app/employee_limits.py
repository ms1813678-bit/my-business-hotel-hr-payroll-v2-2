"""Salary bounds shared by the employee create and edit routes.

Mo approved the maximum basic salary on 6 Dec 2026 (through Main, batch 46): one million Egyptian pounds. The
minimum stays the existing rule (a basic salary must be greater than zero). Both bounds are checked in one place so
create and edit cannot drift apart.
"""
from decimal import Decimal

MAX_BASIC_SALARY = Decimal("1000000")


def basic_salary_out_of_range(value: Decimal) -> bool:
    """True when a submitted basic salary is zero, negative, or above the approved maximum."""
    return value <= 0 or value > MAX_BASIC_SALARY

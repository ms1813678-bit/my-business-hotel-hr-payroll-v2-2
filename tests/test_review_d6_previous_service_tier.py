"""D6 - previous service outside the hotel must reach the 30-day tier, both in the tier the workbook
prints and in the day segments the month is actually earned from.

Article 124 of law 14/2025 counts ten completed years "with one employer or more", so five finished
years elsewhere plus six in the hotel is the 30-day category. The test states the two numbers a person
sees and is paid by: the resolved tier for the month, and the (tier, from_day, to_day) runs the accrual
is computed from. It does not assert which function produced them.
"""
from datetime import date
from decimal import Decimal

from app.department_workbook_source import read_workbook_source
from app.department_workbook_tiers import resolve_workbook_tiers
from app.leave_policy_preview import LeavePolicy
from tests.test_department_workbook_source import source_context  # noqa: F401


def test_previous_service_gives_tier_30_in_the_printed_tier_and_in_the_earned_segments(source_context):  # noqa: F811
    db, employee, args = source_context
    args = {**args, 'month_start': date(2026, 1, 1)}
    employee.hire_date = date(2020, 1, 1)          # 6 completed years in the hotel at January 2026
    employee.birth_date = date(1990, 1, 1)         # 35: the age route is not what qualifies here
    employee.prior_insurance_years = Decimal(0)    # and neither is the insurance route
    employee.previous_service_years = 5            # 5 finished years with another employer
    db.flush()

    policy = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))
    month = date(2026, 1, 1)
    evidence = resolve_workbook_tiers(
        facts=read_workbook_source(db, **args),
        policy=policy,
        age_evaluation_dates={month: month},
        current_insurance_years={(employee.id, month): Decimal(0)},
    )

    # 6 + 5 = 11 completed years with one employer or more: the 30-day category.
    assert evidence.tiers[employee.id, month] == 30
    # The month is earned from these runs. They must carry the same 30, or the workbook prints one
    # tier while the accrual pays another.
    assert evidence.segments[employee.id, month] == ((30, 1, 31),)

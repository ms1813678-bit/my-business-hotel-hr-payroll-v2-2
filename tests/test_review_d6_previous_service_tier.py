"""D6, corrected by Main on 9 Dec 2026: the ten years that open the 30-day category are ten years in the hotel.

Mo decided on 30 Nov 2026 that ten years of service in the hotel, age 50, or ten insurance years open the 30-day
tier, and that service with another employer reaches the tier through the insurance-years counter rather than by being
added to the hotel's years. The first version of this test asserted the opposite, so it is rewritten here to state the
owner's rule: the tier the workbook prints and the runs the month is earned from must both carry it.

Source, so this is never dropped as somebody's guess: `/memory/knowledge/decisions/my-business-hotel-leave-attendance-rules.md`,
section "Tiers (15 / 21 / 30 days) - Nov 30, 2026 rules", the 30-day bullet (line 27): "30 days when the employee reaches
50 years of age, 10 years of service at the hotel, or 10 insurance years - whichever comes first (voice 00:43; 10 service
years alone suffice, 01:26; reconfirmed Dec 1, 2026 19:31 and the business-rules guide corrected to match)". Main's
9 Dec 2026 account that previous service had been added was his own error, corrected to Mo at 00:16 on 10 Dec 2026
(Main, 10 Dec 2026, 03:10). The rule is the hotel's own years plus the insurance counter; the code and this test follow it.
"""
from datetime import date
from decimal import Decimal

from app.department_workbook_source import read_workbook_source
from app.department_workbook_tiers import resolve_workbook_tiers
from app.leave_policy_preview import LeavePolicy
from tests.test_department_workbook_source import source_context  # noqa: F401

MONTH = date(2026, 1, 1)
POLICY = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))


def _evidence(db, employee, args):
    employee.birth_date = date(1990, 1, 1)   # 35: the age route is not what qualifies in these cases
    db.flush()
    return resolve_workbook_tiers(
        facts=read_workbook_source(db, **{**args, 'month_start': MONTH}),
        policy=POLICY,
        age_evaluation_dates={MONTH: MONTH},
        current_insurance_years={(employee.id, MONTH): Decimal(0)},
    )


def test_ten_years_in_the_hotel_open_the_thirty_day_tier(source_context):  # noqa: F811
    db, employee, args = source_context
    employee.hire_date = date(2015, 1, 1)      # 11 completed years in the hotel at January 2026
    employee.prior_insurance_years = Decimal(0)
    employee.previous_service_years = 0
    evidence = _evidence(db, employee, args)
    assert evidence.tiers[employee.id, MONTH] == 30
    assert evidence.segments[employee.id, MONTH] == ((30, 1, 31),), (
        "the month must be earned from the same tier the workbook prints")


def test_previous_service_alone_does_not_open_it(source_context):  # noqa: F811
    db, employee, args = source_context
    employee.hire_date = date(2020, 1, 1)      # 6 completed years in the hotel at January 2026
    employee.prior_insurance_years = Decimal(0)
    employee.previous_service_years = 5        # five finished years elsewhere: the insurance route, not this one
    evidence = _evidence(db, employee, args)
    assert evidence.tiers[employee.id, MONTH] == 21
    assert evidence.segments[employee.id, MONTH] == ((21, 1, 31),)


# The insurance-years route is checked against both rules in tests/test_tier_rules_agree.py, which needs no workbook
# source and states the two numbers directly.

"""The resolved tier and the tier the month is earned from must be the same number (Main, 9 Dec 2026).

They are computed in two places, `leave_tier_preview.annual_tier_preview` and `department_workbook_tiers.day_tier`.
When they disagree the workbook prints one figure and the accrual pays another, which is how the 45-day category and
the previous-service question both went wrong. These three cases are Mo's rule of 30 Nov 2026: age 50, ten years in
the hotel, ten insurance years.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.department_workbook_tiers import day_tier
from app.leave_policy_preview import LeavePolicy
from app.leave_tier_preview import annual_tier_preview

DAY = date(2026, 6, 1)
POLICY = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))


def _both(*, hired, born, insured, disability=False, previous_service_years=0):
    preview = annual_tier_preview(service_year=DAY.year - hired.year + 1, age_years=DAY.year - born.year,
                                  insured_years=insured, policy=POLICY,
                                  previous_service_years=previous_service_years, disability=disability).tier
    earned = day_tier(policy=POLICY, hired=hired, born=born, insured=insured, day=DAY, disability=disability)
    return preview, earned


@pytest.mark.parametrize("case,kwargs,expected", [
    ("age 50", dict(hired=date(2024, 1, 1), born=date(1976, 3, 1), insured=Decimal(0)), 30),
    ("ten years in the hotel", dict(hired=date(2015, 1, 1), born=date(1990, 1, 1), insured=Decimal(0)), 30),
    ("ten insurance years", dict(hired=date(2024, 1, 1), born=date(1990, 1, 1), insured=Decimal(10)), 30),
    ("first year", dict(hired=date(2026, 1, 1), born=date(1990, 1, 1), insured=Decimal(0)), 15),
    ("second year", dict(hired=date(2024, 6, 1), born=date(1990, 1, 1), insured=Decimal(0)), 21),
    ("disability", dict(hired=date(2024, 6, 1), born=date(1990, 1, 1), insured=Decimal(0), disability=True), 45),
])
def test_the_two_rules_agree(case, kwargs, expected):
    preview, earned = _both(**kwargs)
    assert (preview, earned) == (expected, expected), f"{case}: preview said {preview}, the month earns {earned}"


def test_previous_service_does_not_move_either_of_them():
    preview, earned = _both(hired=date(2020, 1, 1), born=date(1990, 1, 1), insured=Decimal(0),
                            previous_service_years=5)
    assert (preview, earned) == (21, 21), (
        "service elsewhere reaches the tier through the insurance counter, not by adding years here")

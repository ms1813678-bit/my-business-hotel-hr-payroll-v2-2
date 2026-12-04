"""Item 9 (a): employee-level leave earning oracles on real PostgreSQL, synthetic employees, hand-computed fractions.
Each case is one reviewed month for one employee (policy: service-year step on the anniversary day, age-50 step on the
birthday when the switch is on, 30 at 10 years of service). Annual earned = tier/12 for a whole month; a month with a
switch day is the day-weighted mean of its segments. Month lengths: Nov 30, Dec 31, Feb 2025 28. Posting is then checked
for exact fractions in the ledger. Characterization of the source; no policy claim."""
from datetime import date
from fractions import Fraction as F

import pytest
from sqlalchemy import select

from app.leave_month_earning import apply_month_earning, review_month_earning
from app.leave_ledger_read import ledger_amount
from app.leave_workflow import leave_balance
from app.models import LeaveBalanceTransaction, LeaveType
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_month_earning_day_exact_pg import annual, build, clock_in_2028  # noqa

AGE = dict(tier30_by_age_50=True)

CASES = [
    # id, hire, birth, flags, month, segments (None = whole month), expected annual earned
    ('first-year-whole-month-tier15', date(2026, 6, 1), date(1990, 1, 1), None, date(2026, 12, 1), None, F(15, 12)),
    ('anniversary-on-day-1-no-split-tier21', date(2025, 12, 1), date(1990, 1, 1), None, date(2026, 12, 1), None, F(21, 12)),
    ('anniversary-day-20-splits-dec', date(2025, 12, 20), date(1990, 1, 1), None, date(2026, 12, 1),
     [[15, 1, 19], [21, 20, 31]], F(19, 31) * F(15, 12) + F(12, 31) * F(21, 12)),
    ('ten-years-service-on-day-1-is-tier30', date(2016, 12, 1), date(1990, 1, 1), None, date(2026, 12, 1),
     None, F(30, 12)),   # tier 30 for the whole month: one segment equal to the month tier is the whole-month rule, no marker
    ('ten-years-service-on-day-10-splits-dec', date(2016, 12, 10), date(1990, 1, 1), None, date(2026, 12, 1),
     [[21, 1, 9], [30, 10, 31]], F(9, 31) * F(21, 12) + F(22, 31) * F(30, 12)),
    ('age-50-on-15-dec-splits', date(2020, 1, 1), date(1976, 12, 15), AGE, date(2026, 12, 1),
     [[21, 1, 14], [30, 15, 31]], F(14, 31) * F(21, 12) + F(17, 31) * F(30, 12)),
    ('age-50-switch-off-ignores-birthday', date(2020, 1, 1), date(1976, 12, 15), None, date(2026, 12, 1), None, F(21, 12)),
    ('29-feb-hire-anniversary-is-28-feb-2025', date(2024, 2, 29), date(1990, 1, 1), None, date(2025, 2, 1),
     [[15, 1, 27], [21, 28, 28]], F(27, 28) * F(15, 12) + F(1, 28) * F(21, 12)),
    ('29-feb-birthday-turns-50-on-28-feb-2026', date(2020, 1, 1), date(1976, 2, 29), AGE, date(2026, 2, 1),
     [[21, 1, 27], [30, 28, 28]], F(27, 28) * F(21, 12) + F(1, 28) * F(30, 12)),
]


@pytest.mark.parametrize('name,hire,birth,flags,month,segments,expected', CASES, ids=[c[0] for c in CASES])
def test_employee_month_plan_matches_the_hand_oracle_and_posts_exact_fractions(history_context, name, hire, birth, flags, month,
                                                                              segments, expected):
    db, _actor, auth, fact = history_context
    employee, args, _mark = build(db, auth, fact, hire, month, birth=birth, policy_flags=flags)
    selection = args(month)
    review = review_month_earning(db, **selection)
    plan = review['plan']
    assert annual(plan) == expected
    if segments is None:
        assert 'tier_segments' not in plan, (name, plan['tier_segments'])
    else:
        assert plan['tier_segments'] == segments
    annual_type = db.scalar(select(LeaveType.id).where(LeaveType.code == 'annual'))
    before = F(leave_balance(db, employee.id, annual_type))
    apply_month_earning(db, operation_id='a' * 64, reviewed_digest=review['reviewed_digest'], human_confirmed=True,
                        reason='Synthetic oracle post', **selection)
    after = F(leave_balance(db, employee.id, annual_type))
    assert after - before == expected                           # exact: no rounding in the ledger
    rows = list(db.scalars(select(LeaveBalanceTransaction).where(LeaveBalanceTransaction.employee_id == employee.id,
                                                                  LeaveBalanceTransaction.leave_type_id == annual_type)
                           .order_by(LeaveBalanceTransaction.id)))
    assert F(ledger_amount(rows[-1])) == expected

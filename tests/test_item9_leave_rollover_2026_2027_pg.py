"""Item 9 (a): leave earning across the 2026 -> 2027 rollover on real PostgreSQL, synthetic employee, hand oracle.
Hired 2025-12-10, opening baseline 2026-11-01. The first anniversary is 2026-12-10, so December 2026 splits at day 10
(tier 15 for days 1-9, tier 21 from day 10) and January 2027 is a whole tier-21 month and is recorded normally (Mo 4 Dec 2026 21:25, answer "1": the 2026 close is only required before a cash-out or a carry out of 2026's balance); November 2026 is whole tier 15.
Each month is reviewed (the plan is the evidence), then posted in order, as the source requires. Characterization of the source; no policy claim."""
from datetime import date, timedelta

import pytest
from fractions import Fraction

from app.leave_month_earning import apply_month_earning, review_month_earning
from app.models import LeaveRegisterEntry
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_month_earning_day_exact_pg import annual, build, clock_in_2028  # noqa


def test_nov_dec_jan_earn_across_the_year_boundary(history_context):
    db, _actor, auth, fact = history_context
    employee, args, _mark = build(db, auth, fact, date(2025, 12, 10), date(2026, 11, 1))
    for n in range(35, 92):                                     # the helper covers 35 days; extend to 31 Jan 2027
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 11, 1) + timedelta(days=n), code='',
                                  source='reviewed-return', recorded_by='synthetic'))
    db.flush()
    plans = []
    for k, month in enumerate((date(2026, 11, 1), date(2026, 12, 1))):
        selection = args(month)
        review = review_month_earning(db, **selection)
        plans.append(review['plan'])
        apply_month_earning(db, operation_id=str(k + 1) * 64, reviewed_digest=review['reviewed_digest'],
                            human_confirmed=True, reason='Synthetic sequential post', **selection)
    nov, dec = plans
    # Mo 4 Dec 2026 21:25, answer "1" (through Main): January is recorded normally; the 2026 close is only required before
    # a cash-out or a carry out of 2026's balance.
    january = review_month_earning(db, **args(date(2027, 1, 1)))
    assert january['plan']['tier'] == 21
    assert 'tier_segments' not in nov and nov['tier'] == 15 and annual(nov) == Fraction(15, 12)
    assert dec['tier_rule'] == 'day_exact_v1' and dec['tier_segments'] == [[15, 1, 9], [21, 10, 31]]
    assert annual(dec) == Fraction(9, 31) * Fraction(15, 12) + Fraction(22, 31) * Fraction(21, 12)

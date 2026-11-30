# ruff: noqa: F811
"""Year-2 below-half branch end to end: net < half of the full entitlement -> cash = net, carry 0, one real debit."""
import inspect

from fractions import Fraction

import pytest
from sqlalchemy import select

from app.leave_annual_settlement_store import apply_annual_settlement, review_annual_settlement_apply
from app.leave_year2_net_source import review_year2_net_source
from app.leave_year2_recorded_source import build_year2_recorded_source
from app.leave_year2_recorded_source_v2 import build_year2_recorded_source_v2
from app.models import LeaveAnnualSettlement, LeaveBalanceTransaction
from tests.test_l8_year2_net_source import FULL
from tests.test_l8_year2_post_cash import settled_2026  # noqa: F401
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_leave_cash_out import payroll
import tests.test_l8_year2_post_cash as post_cash


import tests.test_l8_year2_net_source as _net

_src = inspect.getsource(_net.test_year2_net_annual_category_with_annual_grant_attribution)
_src = _src[_src.index('def '):]
_src = _src.replace('def test_year2_net_annual_category_with_annual_grant_attribution', 'def below_half_year', 1)
_old = "code='', source='synthetic'"
assert _old in _src
_src = _src.replace(_old, "code='A' if (month == 9 and day.day <= USED_SEPT_DAYS) else '', source='synthetic'")
_src = _src[:_src.index('    result = review_year2_net_source(db, **args)')] + '    return db, args\n'
USED_SEPT_DAYS = 15   # annual days used in September 2026, outside the old grant window (the expiry guard refuses usage inside it)
_net.USED_SEPT_DAYS = USED_SEPT_DAYS
exec(_src, vars(_net))
below_half_year = _net.below_half_year


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_year2_below_half_net_is_paid_out_whole_with_nothing_carried(prior_year, monkeypatch):
    from datetime import date
    from app.leave_exact_amount import as_fraction
    monkeypatch.setattr('app.leave_cash_out.datetime', post_cash.Clock)
    db, args = below_half_year(prior_year, monkeypatch)
    e, t = args['employee_id'], args['leave_type_id']
    # 1. year-2 net source (read-only) and 2. its recorded completed-year v1 source: same amount, same net digest chain
    net = review_year2_net_source(db, **args)
    n = as_fraction(net['amount'])
    v1 = build_year2_recorded_source(db, **args)
    assert v1['amount'] == n and v1['posting_allowed'] is False
    # the net is own year-tagged rows plus usage attributed to the earlier grant, added back exactly once
    assert n == as_fraction(net['own_rows_amount']) + as_fraction(net['attributed']) and as_fraction(net['attributed']) > 0
    assert 0 < n < Fraction(21, 2)   # below half of the full entitlement: the branch this file exists for
    # 3. annual settlement review binds that source and applies the owner's rule exactly
    monkeypatch.setattr('app.leave_carry_expiry.datetime', post_cash.Clock)
    from app.leave_carry_expiry import review_carry_expiry, apply_carry_expiry
    old = db.scalar(select(LeaveAnnualSettlement).where(LeaveAnnualSettlement.source_year == 2025))
    expiry = dict(grant_kind='annual', grant_id=old.id, employee_id=e, leave_type_id=t, evaluated_on=date(2027, 1, 2),
        reason='Synthetic explicit old annual expiry',
        **{k: args[k] for k in ('actor_id', 'session_id', 'session_version', 'expected_epoch')})
    reviewed = review_carry_expiry(db, **expiry)
    apply_carry_expiry(db, operation_id='8' * 64, reviewed_digest=reviewed['reviewed_digest'], human_confirmed=True, **expiry)
    _run, item = payroll(db, prior_year[1], start=date(2026, 12, 1), end=date(2026, 12, 31), status='draft')
    selection = dict(source_selection=args, full_annual_entitlement=None, payroll_item_id=item.id,
        available_from=None, available_through=None, reason='Synthetic year2 below-half composition')   # nothing carried: no window
    review = review_annual_settlement_apply(db, **selection)
    annual = review['plan']['annual']
    assert annual['source']['version'] == 'year2-recorded-v1'
    assert Fraction(annual['source']['net_amount']) == n and Fraction(annual['remaining']) == n
    cash = Fraction(annual['cash_days'])
    carry = Fraction(annual['carried_days'])
    assert cash == n and carry == 0   # owner rule below half: the whole net is cash, nothing carried
    apply_annual_settlement(db, operation_id='9' * 64, reviewed_digest=review['reviewed_digest'], human_confirmed=True, **selection)
    # 4. the real cash debit exists once, and post-cash v2 = pre-cash net minus exactly that debit
    rows = db.scalars(select(LeaveBalanceTransaction).where(LeaveBalanceTransaction.employee_id == e,
        LeaveBalanceTransaction.earning_year == 2026, LeaveBalanceTransaction.source_operation_key.like('leave_cashout:%'))).all()
    assert len(rows) == 1 and as_fraction(rows[0].days_delta) == -cash
    v2 = build_year2_recorded_source_v2(db, **args)
    proof = v2['stored']['source']
    assert [a['kind'] for a in proof['allocations']] == ['cash'] and proof['allocations'][0]['ledger_id'] == rows[0].id
    assert Fraction(proof['base']['carried_amount']) == n and Fraction(proof['net_amount']) == n - cash == carry == 0
    assert v2['posting_allowed'] is False

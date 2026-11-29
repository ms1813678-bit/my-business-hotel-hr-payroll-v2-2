"""Each receipt-verifying caller must consult receipt_tier_rule_matches for every monthly receipt and fail closed when it says no.

A marker-bearing receipt whose live day segments changed is refused (unit rule: tests/test_tier_day_exact.py). Here each caller is
shown to call the rule once per receipt with that receipt's month key, and to refuse when the rule answers no.
Removing the call from a caller makes the matching test fail. Synthetic data only."""
import pytest
from sqlalchemy import select

import app.department_workbook_tiers as tiers_module
from app.leave_completed_year_source import review_completed_year_source
from app.leave_year2_net_source import review_year2_net_source
from app.models import LeaveMonthEarning
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_l8_source_year_cash_binding import FULL
from tests.test_l8_year2_net_source import full_year


def spy(monkeypatch, module, answer):
    calls = []
    real = tiers_module.receipt_tier_rule_matches

    def fake(old, tiers, key):
        calls.append(key)
        return real(old, tiers, key) if answer is None else answer
    monkeypatch.setattr(module, 'receipt_tier_rule_matches', fake)
    return calls


def receipt_months(db, employee_id):
    return sorted(db.scalars(select(LeaveMonthEarning.month_start).where(LeaveMonthEarning.employee_id == employee_id)).all())


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_completed_year_source_consults_the_rule_per_receipt_and_refuses_on_no(prior_year, monkeypatch):
    import app.leave_completed_year_source as module
    db, employee, _kinds, args = prior_year
    calls = spy(monkeypatch, module, None)
    review_completed_year_source(db, **args)
    assert sorted(m for _i, m in calls) == [m for m in receipt_months(db, employee.id) if m.year == args['source_year']]
    assert {i for i, _m in calls} == {employee.id}
    spy(monkeypatch, module, False)
    with pytest.raises(ValueError, match='Live earned month tier'):
        review_completed_year_source(db, **args)


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_year2_net_source_consults_the_rule_per_receipt_and_refuses_on_no(prior_year, monkeypatch):
    import app.leave_year2_net_source as module
    db, args = full_year(prior_year, monkeypatch)
    calls = spy(monkeypatch, module, None)
    review_year2_net_source(db, **args)
    assert sorted(m for _i, m in calls) == [m for m in receipt_months(db, args['employee_id']) if m.year == 2026]
    spy(monkeypatch, module, False)
    with pytest.raises(ValueError):
        review_year2_net_source(db, **args)


@pytest.mark.parametrize('prior_year', [{'hire_date': FULL, 'used_annual': 6}], indirect=True)
def test_year_transition_verifier_consults_the_rule_per_receipt_and_refuses_on_no(prior_year, monkeypatch):
    """verify_transition_for_month runs when the next year's first month is reviewed, over the recorded 2025 checkpoint."""
    from app.leave_month_earning import review_month_earning
    from tests.test_leave_next_year_earning import next_month
    db, call = next_month(prior_year)
    calls = spy(monkeypatch, tiers_module, None)
    review_month_earning(db, **call)
    assert sorted(m for _i, m in calls if m.year == 2025) == [m for m in receipt_months(db, prior_year[1].id) if m.year == 2025]
    spy(monkeypatch, tiers_module, False)
    with pytest.raises(ValueError, match='tier or opening changed'):
        review_month_earning(db, **call)

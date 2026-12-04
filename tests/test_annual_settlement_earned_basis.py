"""Annual settlement on the earned basis (Mo 30 Nov 2026 1:01:09 AM "يبقي 2" and 1:03:26 AM "توصيتك", option 1):
cash is up to half of the annual days actually earned that year, day-weighted, for every employee including a part-year hire.
Older plans (explicit 15/21/30 entitlement) keep verifying. Synthetic data only."""
from datetime import date
from fractions import Fraction

import pytest

from app.leave_annual_settlement import annual_settlement_split
from app.leave_annual_settlement_source import review_annual_settlement
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa


def split(**kw):
    base = dict(remaining=Fraction(15, 2), hire_date=date(2026, 1, 5), source_year=2026, other_half_action='carry', annual_release_proven=True)
    return annual_settlement_split(**{**base, **kw})


def test_part_year_hire_earned_7_5_gets_cash_up_to_3_75_not_7_5():
    new = split(earned_year_days=Fraction(15, 2))
    assert (new.cash_days, new.carried_days) == (Fraction(15, 4), Fraction(15, 4))
    old = split(full_annual_entitlement=15)       # the pure arithmetic of the earlier basis; no service path reaches it any more
    assert old.cash_days == Fraction(15, 2) and old.carried_days == 0


def test_cash_is_capped_by_the_remaining_balance_on_the_earned_basis():
    assert split(earned_year_days=Fraction(15), remaining=Fraction(2)).cash_days == 2
    assert split(earned_year_days=Fraction(15), remaining=Fraction(9)).cash_days == Fraction(15, 2)


def test_zero_remaining_must_carry_and_november_hire_keeps_preservation_on_the_earned_basis():
    with pytest.raises(ValueError, match='explicit carry'):
        split(earned_year_days=Fraction(15), remaining=Fraction(0), other_half_action='zero')
    late = split(earned_year_days=Fraction(5, 4), hire_date=date(2026, 11, 20), remaining=Fraction(5, 4))
    assert late.cash_days == 0 and late.late_year_preservation


@pytest.mark.parametrize('kw', [dict(), dict(earned_year_days=Fraction(-1)), dict(earned_year_days=7.5), dict(earned_year_days=Fraction(5), full_annual_entitlement=15)])
def test_exactly_one_basis_with_an_exact_nonnegative_amount(kw):
    with pytest.raises(ValueError):
        split(**kw)


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 6}], indirect=True)
def test_full_year_employee_earned_basis_equals_the_entitlement_basis(prior_year):
    db, employee, kinds, args = prior_year
    sel = {**args, 'leave_type_id': kinds['A']}
    new = review_annual_settlement(db, source_selection=sel, full_annual_entitlement=None, other_half_action='carry')['plan']
    assert new['settlement_basis'] == 'earned_year_v1' and new['earned_year_days'] == '15/1' and 'full_annual_entitlement' not in new
    assert (new['cash_days'], new['carried_days']) == ('15/2', '3/2')
    with pytest.raises(ValueError, match='earned-year basis'):
        review_annual_settlement(db, source_selection=sel, full_annual_entitlement=15, other_half_action='carry')


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 7, 1)}], indirect=True)
def test_part_year_hire_in_a_real_year_gets_half_of_what_was_earned(prior_year):
    db, employee, kinds, args = prior_year
    sel = {**args, 'leave_type_id': kinds['A']}
    new = review_annual_settlement(db, source_selection=sel, full_annual_entitlement=None, other_half_action='carry')['plan']
    assert new['earned_year_days'] == '15/2'                      # six months at 15 a year
    assert new['remaining'] == '15/2' and new['cash_days'] == '15/4' and new['carried_days'] == '15/4'


@pytest.mark.parametrize('prior_year,cash,carry', [
    ({'hire_date': date(2025, 1, 1), 'used_annual': 6}, '15/2', '3/2'),
    ({'hire_date': date(2025, 7, 1)}, '15/4', '15/4'),
], indirect=['prior_year'])
def test_earned_basis_applies_atomically_and_replays(prior_year, cash, carry):
    from sqlalchemy import func, select
    from app.leave_annual_settlement_store import apply_annual_settlement, review_annual_settlement_apply
    from app.leave_workflow import leave_balance
    from app.models import LeaveAnnualSettlement, LeaveCashOut
    from tests.test_leave_cash_out import payroll
    db, employee, kinds, args = prior_year
    _run, item = payroll(db, employee, start=date(2025, 12, 1), end=date(2025, 12, 31), status='draft')
    selection = dict(source_selection={**args, 'leave_type_id': kinds['A']}, full_annual_entitlement=None, payroll_item_id=item.id,
        available_from=date(2026, 1, 1), available_through=date(2026, 4, 30), reason='Synthetic earned-basis close')
    reviewed = review_annual_settlement_apply(db, **selection)
    assert reviewed['plan']['annual']['cash_days'] == cash
    confirm = dict(operation_id='f' * 64, reviewed_digest=reviewed['reviewed_digest'], human_confirmed=True, **selection)
    result = apply_annual_settlement(db, **confirm)
    assert Fraction(result['carry_days']) == Fraction(carry) and leave_balance(db, employee.id, kinds['A']) == Fraction(carry)
    assert db.scalar(select(func.count()).select_from(LeaveCashOut)) == 1
    assert db.scalar(select(func.count()).select_from(LeaveAnnualSettlement)) == 1
    assert apply_annual_settlement(db, **confirm) == result                 # replay re-verifies the recorded plan against the rule


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 6}], indirect=True)
def test_forged_earned_year_days_or_mixed_bases_fail_the_recorded_plan_check(prior_year, monkeypatch):
    import app.leave_recorded_source_versions as versions
    monkeypatch.setattr(versions, 'verify_versioned_recorded_source', lambda *a, **k: None)   # the source check is covered elsewhere; here only the rule
    from types import SimpleNamespace
    from app.leave_annual_settlement_store import _verify_plan_rule
    db, employee, kinds, args = prior_year
    plan = review_annual_settlement(db, source_selection={**args, 'leave_type_id': kinds['A']}, full_annual_entitlement=None,
        other_half_action='carry')['plan']
    row = SimpleNamespace(employee_id=employee.id, source_year=args['source_year'], leave_type_id=kinds['A'])
    _verify_plan_rule(db, plan, row)                                              # the honest plan passes
    for forged in ({**plan, 'earned_year_days': '30/1'}, {**plan, 'full_annual_entitlement': 15}):
        with pytest.raises(ValueError, match='violates the settlement rule'):
            _verify_plan_rule(db, forged, row)


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 6}], indirect=True)
def test_earned_days_count_only_the_source_year_in_a_second_year(prior_year, monkeypatch):
    from app.leave_annual_settlement_source import year_earned_annual_days
    from tests.test_l8_year2_net_source import full_year
    db, args = full_year(prior_year, monkeypatch)
    employee_id = args['employee_id']
    assert year_earned_annual_days(db, employee_id=employee_id, source_year=2025) == 15
    assert year_earned_annual_days(db, employee_id=employee_id, source_year=2026) == 21       # service year 2 earns at 21


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 7, 1)}], indirect=True)
def test_a_part_year_plan_with_the_marker_stripped_and_an_explicit_entitlement_is_refused(prior_year, monkeypatch):
    """A forged downgrade: cash 15/2 and carry 0 under an explicit 15 on a part-year plan (honest earned basis gives 15/4 and 15/4)."""
    from types import SimpleNamespace
    import app.leave_recorded_source_versions as versions
    from app.leave_annual_settlement_store import _verify_plan_rule
    monkeypatch.setattr(versions, 'verify_versioned_recorded_source', lambda *a, **k: None)
    db, employee, kinds, args = prior_year
    plan = review_annual_settlement(db, source_selection={**args, 'leave_type_id': kinds['A']}, full_annual_entitlement=None,
        other_half_action='carry')['plan']
    row = SimpleNamespace(employee_id=employee.id, source_year=args['source_year'], leave_type_id=kinds['A'])
    _verify_plan_rule(db, plan, row)
    forged = {k: v for k, v in plan.items() if k not in ('settlement_basis', 'earned_year_days')}
    forged.update(full_annual_entitlement=15, cash_days='15/2', carried_days='0/1')
    with pytest.raises(ValueError, match='violates the settlement rule'):
        _verify_plan_rule(db, forged, row)
    unmarked = {k: v for k, v in plan.items() if k != 'settlement_basis'}
    with pytest.raises(ValueError, match='violates the settlement rule'):
        _verify_plan_rule(db, unmarked, row)


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 7, 1)}], indirect=True)
def test_new_review_and_apply_refuse_an_explicit_entitlement(prior_year):
    from app.leave_annual_settlement_store import apply_annual_settlement, review_annual_settlement_apply
    db, employee, kinds, args = prior_year
    selection = dict(source_selection={**args, 'leave_type_id': kinds['A']}, full_annual_entitlement=15, payroll_item_id=None,
        available_from=date(2026, 1, 1), available_through=date(2026, 4, 30), reason='Synthetic')
    with pytest.raises(ValueError, match='earned-year basis'):
        review_annual_settlement_apply(db, **selection)
    with pytest.raises(ValueError, match='earned-year basis'):
        apply_annual_settlement(db, operation_id='a' * 64, reviewed_digest='b' * 64, human_confirmed=True, **selection)


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 7, 1)}], indirect=True)
def test_the_store_refuses_an_explicit_entitlement_before_it_reviews_anything(prior_year, monkeypatch):
    """The refusal sits at the store door, so the review underneath is never reached."""
    import app.leave_annual_settlement_store as store
    def reached(*a, **k):
        raise RuntimeError('review reached')
    monkeypatch.setattr(store, '_review', reached)
    db, employee, kinds, args = prior_year
    for call, extra in ((store.review_annual_settlement_apply, {}), (store.apply_annual_settlement, dict(operation_id='a' * 64, reviewed_digest='b' * 64, human_confirmed=True))):
        with pytest.raises(ValueError, match='earned-year basis'):
            call(db, source_selection={**args, 'leave_type_id': kinds['A']}, full_annual_entitlement=15, payroll_item_id=None,
                 available_from=date(2026, 1, 1), available_through=date(2026, 4, 30), reason='Synthetic', **extra)


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1)}], indirect=True)
def test_a_corrected_month_moves_the_earned_year_and_its_cap(prior_year):
    """M1: a corrected month keeps its original receipt, so the cap must follow the correction, not the receipt."""
    from app.leave_annual_settlement_source import year_earned_annual_days
    from app.leave_month_correction import apply_month_correction, review_month_correction
    db, employee, kinds, args = prior_year
    assert year_earned_annual_days(db, employee_id=employee.id, source_year=2025) == 15
    auth = {k: args[k] for k in ('actor_id', 'session_id', 'session_version', 'expected_epoch')}
    reason = 'Synthetic December correction'
    call = dict(employee_id=employee.id, month_start=date(2025, 12, 1), corrected_earned={'A': Fraction(1, 2)},
                evaluated_on=date(2026, 1, 2), **auth)
    review = review_month_correction(db, reason=reason, **call)
    apply_month_correction(db, operation_id='e' * 64, reviewed_digest=review['reviewed_digest'],
                           human_confirmed=True, reason=reason, **call)
    # December was 1.25 and is now 0.5: 15 - 1.25 + 0.5 = 14.25, and cash is at most half of that.
    assert year_earned_annual_days(db, employee_id=employee.id, source_year=2025) == Fraction(57, 4)
    plan = review_annual_settlement(db, source_selection={**args, 'leave_type_id': kinds['A']},
                                    full_annual_entitlement=None, other_half_action='carry')['plan']
    assert plan['earned_year_days'] == '57/4' and plan['cash_days'] == '57/8'

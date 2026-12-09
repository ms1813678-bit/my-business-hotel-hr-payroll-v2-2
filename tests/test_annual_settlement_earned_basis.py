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


def _december_hire(history_context, monkeypatch, hire=date(2025, 12, 1)):
    """A December 2025 hire with a full register to the end of January 2026.

    A hire on the 1st releases on the hire date itself (Mo 4 Dec 2026 20:55), so a test that needs a held December
    month hires on the 15th: its release date is 1 January and December stays held until a post reaches that date.

    The year-transition checkpoint gate is covered by its own suite; here only the year of an earned entry matters.
    """
    import app.leave_year_transition as transitions
    monkeypatch.setattr(transitions, 'verify_transition_for_month', lambda *a, **kw: [])
    from datetime import timedelta
    from decimal import Decimal
    from sqlalchemy import select
    from app.leave_manual_opening_groups import persist_manual_opening_group
    from app.leave_month_earning import apply_month_earning, review_month_earning
    from app.leave_opening_apply import apply_confirmed_opening, review_opening_apply
    from app.leave_opening_source import confirm_opening_source, review_opening_source
    from app.leave_policy_preview import LeavePolicy
    from app.leave_policy_store import persist_policy_version
    from app.models import Employee, EmployeeServicePeriod, LeaveRegisterEntry, LeaveType
    db, _actor, auth, fact = history_context
    employee = db.get(Employee, fact.employee_id)
    employee.hire_date = hire
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=employee.hire_date))
    policy = persist_policy_version(db, policy=LeavePolicy(False, False, True, False, 'calendar', 'prorated', False, (90, 180)),
                                    reason='Synthetic explicit', **auth)
    group, _ = persist_manual_opening_group(db, employee_id=employee.id, balances={c: Decimal(0) for c in ('A', 'W', 'H')},
        effective_start=employee.hire_date, reason='Synthetic baseline', **auth)
    reviewed = review_opening_source(db, group_id=group.id, policy_id=policy.id, **auth)
    selected = confirm_opening_source(db, group_id=group.id, policy_id=policy.id, expected_previous_id=None,
        reviewed_source_sha256=reviewed['source_sha256'], human_confirmed=True, reason='Synthetic confirm', **auth)
    kinds = {c: db.scalar(select(LeaveType.id).where(LeaveType.code == host))
             for c, host in {'A': 'annual', 'W': 'weekly_rest', 'H': 'official_holiday'}.items()}
    opening = review_opening_apply(db, selection_id=selected.id, type_map=kinds, **auth)
    apply_confirmed_opening(db, selection_id=selected.id, type_map=kinds, reviewed_apply_sha256=opening['apply_sha256'],
                            human_confirmed=True, reason='Synthetic opening', **auth)
    day = employee.hire_date
    while day <= date(2026, 1, 31):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day, code='', source='synthetic', recorded_by='synthetic'))
        day += timedelta(days=1)
    db.flush()

    def call(month, evaluated):
        months = [date(month.year, m, 1) for m in range(1, month.month + 1)]
        return dict(selection_id=selected.id, month_start=month, evaluated_on=evaluated,
                    current_insurance_years={(employee.id, m): None for m in months},
                    age_evaluation_dates={m: m for m in months}, **auth)

    def post(month, evaluated, operation):
        args = call(month, evaluated)
        review = review_month_earning(db, **args)
        return apply_month_earning(db, operation_id=operation, reviewed_digest=review['reviewed_digest'],
                                   human_confirmed=True, reason='Synthetic reviewed earning', **args)

    return db, employee, kinds, selected, auth, call, post


def test_a_released_held_month_counts_in_the_year_it_was_earned(history_context, monkeypatch):
    """M15: a held month released inside a later receipt belongs to the year it was earned, not to the receipt's year."""
    from app.leave_annual_settlement_source import year_earned_annual_days
    db, employee, kinds, selected, auth, call, post = _december_hire(history_context, monkeypatch, hire=date(2025, 12, 15))
    december = post(date(2025, 12, 1), date(2025, 12, 31), 'a' * 64)     # partial hire month: annual held
    assert december['held_annual'] != '0/1'
    assert year_earned_annual_days(db, employee_id=employee.id, source_year=2025) == 0
    january = post(date(2026, 1, 1), date(2026, 2, 1), 'b' * 64)         # releases the held December inside January
    earned = [item for item in january['ledger'] if item['category'] == 'A' and item['kind'] == 'earned']
    assert sorted(item['earning_month'] for item in earned) == ['2025-12-01', '2026-01-01']
    released = Fraction(next(item['amount'] for item in earned if item['earning_month'] == '2025-12-01'))
    january_earned = Fraction(next(item['amount'] for item in earned if item['earning_month'] == '2026-01-01'))
    assert year_earned_annual_days(db, employee_id=employee.id, source_year=2025) == released
    assert year_earned_annual_days(db, employee_id=employee.id, source_year=2026) == january_earned


def test_a_standalone_release_counts_in_the_earned_year_and_its_cap(history_context, monkeypatch):
    """The standalone annual release writes only its audit, so the earned-year total has to read it (Main, 4 Dec 2026)."""
    from app.leave_annual_settlement import annual_settlement_split
    from app.leave_annual_settlement_source import review_annual_settlement, year_earned_annual_days
    from app.leave_exact_amount import canonical_amount
    from app.leave_month_earning import apply_annual_release, review_annual_release
    db, employee, kinds, selected, auth, call, post = _december_hire(history_context, monkeypatch, hire=date(2025, 12, 15))
    december = post(date(2025, 12, 1), date(2025, 12, 31), 'a' * 64)
    assert december['held_annual'] != '0/1' and year_earned_annual_days(db, employee_id=employee.id, source_year=2025) == 0
    release = call(date(2025, 12, 1), date(2026, 2, 1))        # the same month, now past the release date
    review = review_annual_release(db, **release)
    assert [held['month'] for held in review['plan']['held']] == ['2025-12-01']
    result = apply_annual_release(db, operation_id='c' * 64, reviewed_digest=review['reviewed_digest'],
                                  human_confirmed=True, reason='Synthetic standalone annual release', **release)
    released = Fraction(result['ledger'][0]['amount'])
    assert year_earned_annual_days(db, employee_id=employee.id, source_year=2025) == released
    assert year_earned_annual_days(db, employee_id=employee.id, source_year=2026) == 0
    # The December hire keeps the days (late-year preservation), so the cap shows in the earned-year figure itself.
    plan = annual_settlement_split(remaining=released, hire_date=employee.hire_date, source_year=2025,
                                   other_half_action='carry', earned_year_days=released, annual_release_proven=True)
    assert plan.carried_days == released
    months = [date(2025, m, 1) for m in range(1, 13)]
    selection = dict(employee_id=employee.id, leave_type_id=kinds['A'], source_year=2025, selection_id=selected.id,
                     reviewed_on=date(2026, 2, 1), current_insurance_years={(employee.id, m): None for m in months},
                     age_evaluation_dates={m: m for m in months}, **auth)
    settlement = review_annual_settlement(db, source_selection=selection, full_annual_entitlement=None,
                                          other_half_action='carry')['plan']
    assert settlement['earned_year_days'] == canonical_amount(released)


def test_the_settlement_accepts_the_45_day_category():
    """Article 124 of law 14/2025 (reviewer, 9 Dec 2026): an employee on the 45-day category settles from 45 days."""
    result = split(full_annual_entitlement=45, remaining=Fraction(20))
    assert result is not None

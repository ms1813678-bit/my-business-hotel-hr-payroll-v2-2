"""Department preparation takes the scheduled tier switches from 2027 (same overlay as real earning); 2026 is untouched.

Owner rule: Mo 28 Nov 2026 18:32:42 "2- تسري من العام 2027 و 2026 كما هي". Synthetic data only."""
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.department_contract import export_confirmed_department, review_confirmed_department_return
from app.department_preparation_workflow import _confirmed_department_projection, prepare_confirmed_source_department_export
from app.leave_manual_opening_groups import persist_manual_opening_group
from app.leave_opening_source import confirm_opening_source, review_opening_source
from app.leave_policy_preview import LeavePolicy
from app.leave_policy_store import persist_policy_version
from app.models import Employee, EmployeeServicePeriod, LeaveBalanceTransaction
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401

OLD = LeavePolicy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))


def build(db, auth, fact, year, start=None, hire=None):
    employee = db.get(Employee, fact.employee_id)
    if hire is not None:
        employee.hire_date = hire
    employee.birth_date = date(1970, 1, 1)                      # age 56/57: tier 30 only when the age switch is on
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2025, 1, 1))); db.flush()
    group, _ = persist_manual_opening_group(db, employee_id=employee.id,
        balances={'A': Decimal(8), 'W': Decimal(2), 'H': Decimal(0)}, effective_start=start or date(year, 5, 17),
        reason='Synthetic source', **auth)
    policy = persist_policy_version(db, policy=OLD, reason='Synthetic explicit policy', **auth)
    review = review_opening_source(db, group_id=group.id, policy_id=policy.id, **auth)
    selected = confirm_opening_source(db, group_id=group.id, policy_id=policy.id, expected_previous_id=None,
        reviewed_source_sha256=review['source_sha256'], reason='Synthetic confirm', human_confirmed=True, **auth)
    months = tuple(date(year, m, 1) for m in range(1, 6))

    def args(**more):
        base = dict(selection_ids=(selected.id,), department_id=employee.department_id, month_start=date(year, 5, 1),
            current_insurance_years={(employee.id, m): None for m in months}, age_evaluation_dates={m: m for m in months})
        return {**base, **auth, **more}
    return employee, args


def schedule(db, auth, year, **flags):
    return persist_policy_version(db, policy=replace(OLD, **flags), reason='Synthetic scheduled tiers',
        effective_from_year=year, **auth)


def earned_annual(projection):
    return projection.employees[0].annual.entitled_through_month_end


def test_2026_is_untouched_by_a_schedule_and_2027_is_not_without_one(history_context):  # noqa: F811
    db, _actor, auth, fact = history_context
    _e, args = build(db, auth, fact, 2026)
    plain, _ = _confirmed_department_projection(db, **args())
    schedule(db, auth, 2027, tier30_by_age_50=True)
    again, _ = _confirmed_department_projection(db, **args())
    assert again.source_digest == plain.source_digest and earned_annual(again) == earned_annual(plain)


def test_2027_uses_the_scheduled_tier_and_binds_it_into_the_digest(history_context):  # noqa: F811
    db, _actor, auth, fact = history_context
    _e, args = build(db, auth, fact, 2027)
    baseline, _ = _confirmed_department_projection(db, **args())
    assert baseline.source_digest == _confirmed_department_projection(db, **args(apply_tier_schedule=False))[0].source_digest
    schedule(db, auth, 2027, tier30_by_age_50=True, annual_deduct_sick=True)
    scheduled, _ = _confirmed_department_projection(db, **args())
    assert scheduled.source_digest != baseline.source_digest
    assert earned_annual(scheduled) > earned_annual(baseline)                   # tier 30 against tier 15
    kept, _ = _confirmed_department_projection(db, **args(apply_tier_schedule=False))
    assert kept.source_digest == baseline.source_digest and earned_annual(kept) == earned_annual(baseline)


def test_a_later_scheduled_year_does_not_apply_early_and_last_saved_wins(history_context):  # noqa: F811
    db, _actor, auth, fact = history_context
    _e, args = build(db, auth, fact, 2027)
    baseline, _ = _confirmed_department_projection(db, **args())
    schedule(db, auth, 2029, tier30_by_age_50=True)
    assert _confirmed_department_projection(db, **args())[0].source_digest == baseline.source_digest
    schedule(db, auth, 2027, tier30_by_age_50=True)
    first, _ = _confirmed_department_projection(db, **args())
    schedule(db, auth, 2027, tier30_by_age_50=False)                             # same year saved again: last saved wins
    last, _ = _confirmed_department_projection(db, **args())
    assert first.source_digest != baseline.source_digest and earned_annual(last) == earned_annual(baseline)


def test_export_return_review_refuses_a_schedule_saved_after_the_export(history_context):  # noqa: F811
    db, _actor, auth, fact = history_context
    _e, args = build(db, auth, fact, 2027)
    schedule(db, auth, 2027, tier30_by_age_50=True)
    before = db.scalar(select(func.count()).select_from(LeaveBalanceTransaction))
    exported = export_confirmed_department(db, **args())
    assert review_confirmed_department_return(db, export_id=exported.export_id, payload=exported.payload, **auth).id > 0
    schedule(db, auth, 2027, tier30_by_age_50=False)                             # the tiers earning will use changed
    with pytest.raises(ValueError, match='source changed'):
        review_confirmed_department_return(db, export_id=exported.export_id, payload=exported.payload, **auth)
    assert db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before


def test_policy_impact_comparison_keeps_the_confirmed_policys_own_tiers():
    import inspect
    from app import leave_policy_impact
    assert 'apply_tier_schedule=False' in inspect.getsource(leave_policy_impact)


def test_month_start_must_be_a_first_of_month_date_before_any_read(history_context):  # noqa: F811
    db, _actor, auth, fact = history_context
    _e, args = build(db, auth, fact, 2027)
    for bad in (date(2027, 5, 2), '2027-05-01', None):
        with pytest.raises(ValueError):
            _confirmed_department_projection(db, **args(month_start=bad))


def test_a_schedule_with_unchanged_tiers_is_still_bound_into_the_digest(history_context):  # noqa: F811
    db, _actor, auth, fact = history_context
    _e, args = build(db, auth, fact, 2027)
    baseline, _ = _confirmed_department_projection(db, **args())
    first = schedule(db, auth, 2027, annual_deduct_sick=True)                    # same tiers as the confirmed policy
    bound, _ = _confirmed_department_projection(db, **args())
    assert earned_annual(bound) == earned_annual(baseline) and bound.source_digest != baseline.source_digest
    assert first.policy_sha256 and _confirmed_department_projection(db, **args(apply_tier_schedule=False))[0].source_digest == baseline.source_digest


def test_2026_uses_a_schedule_effective_2026_and_the_impact_preview_keeps_the_confirmed_tier(history_context):  # noqa: F811
    """Mo 30 Nov 2026 12:08:51 AM "2026 كمان"."""
    db, _actor, auth, fact = history_context
    _e, args = build(db, auth, fact, 2026)
    baseline, _ = _confirmed_department_projection(db, **args())
    schedule(db, auth, 2026, tier30_by_age_50=True)
    scheduled, _ = _confirmed_department_projection(db, **args())
    assert scheduled.source_digest != baseline.source_digest and earned_annual(scheduled) > earned_annual(baseline)
    kept, _ = _confirmed_department_projection(db, **args(apply_tier_schedule=False))
    assert kept.source_digest == baseline.source_digest


def test_projection_splits_the_anniversary_month_by_day_and_binds_the_segments(history_context):  # noqa: F811
    """Day-exact switch (Mo 30 Nov 2026 12:41:15 AM "1"): hired 15 May 2026, May 2027 is 14 days at 15/year and 17 days at 21/year."""
    from decimal import Decimal as D
    db, _actor, auth, fact = history_context
    employee, args = build(db, auth, fact, 2027, start=date(2027, 5, 1), hire=date(2026, 5, 15))
    split, _ = _confirmed_department_projection(db, **args())
    gained = earned_annual(split)
    expected = D(14) / 31 * D(15) / 12 + D(17) / 31 * D(21) / 12
    assert abs(gained - expected) < D('1e-9'), (gained, expected)
    whole = D(21) * 31 / (12 * 31)                                          # the earlier whole-month rule gave 1.75
    assert gained < whole and abs(gained - whole) > D('0.2')

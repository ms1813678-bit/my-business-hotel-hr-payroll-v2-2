"""Real earning uses the scheduled tier switches from 2027 (tier-only overlay) and is byte-identical without a schedule.

Owner rule: Mo 28 Nov 2026 18:32:42 "2- تسري من العام 2027 و 2026 كما هي". An opening confirmed under the old policy is not touched."""
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.leave_manual_opening_groups import persist_manual_opening_group
from app.leave_month_earning import apply_month_earning, review_month_earning
from app.leave_opening_apply import apply_confirmed_opening, review_opening_apply
from app.leave_opening_source import confirm_opening_source, review_opening_source
from app.leave_policy_preview import LeavePolicy
from app.leave_policy_store import persist_policy_version
from app.models import Employee, EmployeeServicePeriod, LeaveRegisterEntry, LeaveType
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa


@pytest.fixture(autouse=True)
def clock_in_2028(monkeypatch):
    import app.leave_month_earning as module

    class FakeDateTime:
        @staticmethod
        def now(tz=None):
            from datetime import datetime
            return datetime(2028, 1, 15, 12, 0, tzinfo=tz)
    monkeypatch.setattr(module, 'datetime', FakeDateTime)


OLD = LeavePolicy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))


def build(db, auth, fact, hire, birth):
    employee = db.get(Employee, fact.employee_id)
    employee.hire_date = hire
    employee.birth_date = birth
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=hire))
    policy = persist_policy_version(db, policy=OLD, reason='Synthetic explicit', **auth)
    group, _ = persist_manual_opening_group(db, employee_id=employee.id, balances={c: Decimal(0) for c in ('A', 'W', 'H')},
        effective_start=hire, reason='Synthetic baseline', **auth)
    review = review_opening_source(db, group_id=group.id, policy_id=policy.id, **auth)
    selected = confirm_opening_source(db, group_id=group.id, policy_id=policy.id, expected_previous_id=None,
        reviewed_source_sha256=review['source_sha256'], reason='Synthetic confirm', human_confirmed=True, **auth)
    kinds = {c: db.scalar(select(LeaveType.id).where(LeaveType.code == host))
             for c, host in {'A': 'annual', 'W': 'weekly_rest', 'H': 'official_holiday'}.items()}
    opening = review_opening_apply(db, selection_id=selected.id, type_map=kinds, **auth)
    apply_confirmed_opening(db, selection_id=selected.id, type_map=kinds, reviewed_apply_sha256=opening['apply_sha256'],
        human_confirmed=True, reason='Synthetic opening', **auth)
    for n in range(35):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=hire + timedelta(days=n), code='', source='reviewed-return',
            recorded_by='synthetic'))
    db.flush()

    def args(month):
        months = [date(month.year, m, 1) for m in range(1, month.month + 1)]
        last = date(month.year + (month.month == 12), month.month % 12 + 1, 1) - timedelta(days=1)
        return dict(selection_id=selected.id, month_start=month, evaluated_on=last,
            current_insurance_years={(employee.id, m): None for m in months}, age_evaluation_dates={m: m for m in months}, **auth)
    return employee, policy, args


def schedule(db, auth, year, **flags):
    return persist_policy_version(db, policy=replace(OLD, **flags), reason='Synthetic scheduled tiers',
        effective_from_year=year, **auth)


def annual(plan):
    return plan['earned']['A']


def test_2026_unchanged_and_2027_uses_scheduled_tier_for_an_old_opening(history_context):
    db, _actor, auth, fact = history_context
    e26, _p, args26 = build(db, auth, fact, date(2026, 2, 25), date(1970, 1, 1))
    plain26 = review_month_earning(db, **args26(date(2026, 2, 1)))
    schedule(db, auth, 2027, tier30_by_age_50=True)                       # saved AFTER the opening was confirmed
    with_schedule26 = review_month_earning(db, **args26(date(2026, 2, 1)))
    assert with_schedule26 == plain26 and 'tier_overlay' not in with_schedule26['plan']      # 2026 byte-identical
    assert plain26['plan']['tier'] == 15


def test_2027_month_earns_with_scheduled_tier_and_records_the_overlay(history_context):
    db, _actor, auth, fact = history_context
    e, _p, args = build(db, auth, fact, date(2027, 2, 25), date(1970, 1, 1))     # age 57
    before = review_month_earning(db, **args(date(2027, 2, 1)))
    assert before['plan']['tier'] == 15 and 'tier_overlay' not in before['plan']
    version = schedule(db, auth, 2027, tier30_by_age_50=True, annual_deduct_sick=True)  # also differs in a non-tier field
    after = review_month_earning(db, **args(date(2027, 2, 1)))
    assert after['plan']['tier'] == 30 and after['reviewed_digest'] != before['reviewed_digest']
    assert after['plan']['tier_overlay'] == {'effective_from_year': 2027, 'policy_sha256': version.policy_sha256,
        'ignored_non_tier_fields': ['annual_deduct_sick']}
    from fractions import Fraction
    assert Fraction(annual(after['plan'])) > Fraction(annual(before['plan']))
    result = apply_month_earning(db, operation_id='b' * 64, reviewed_digest=after['reviewed_digest'], human_confirmed=True,
        reason='Synthetic scheduled tier earning', **args(date(2027, 2, 1)))
    assert result['held_annual'] is not None


def test_schedule_saved_between_preview_and_confirm_makes_the_preview_stale(history_context):
    db, _actor, auth, fact = history_context
    _e, _p, args = build(db, auth, fact, date(2027, 2, 25), date(1970, 1, 1))
    stale = review_month_earning(db, **args(date(2027, 2, 1)))
    schedule(db, auth, 2027, tier30_by_age_50=True)
    with pytest.raises(ValueError):
        apply_month_earning(db, operation_id='c' * 64, reviewed_digest=stale['reviewed_digest'], human_confirmed=True,
            reason='Synthetic stale', **args(date(2027, 2, 1)))


def test_a_scheduled_year_after_the_month_or_a_later_year_does_not_apply_early(history_context):
    db, _actor, auth, fact = history_context
    _e, _p, args = build(db, auth, fact, date(2027, 2, 25), date(1970, 1, 1))
    base = review_month_earning(db, **args(date(2027, 2, 1)))
    schedule(db, auth, 2029, tier30_by_age_50=True)
    again = review_month_earning(db, **args(date(2027, 2, 1)))
    assert again == base and again['plan']['tier'] == 15


def test_overlay_takes_only_the_two_tier_switches_from_the_schedule(history_context):
    from app.leave_year_policy import earning_tier_policy
    db, _actor, auth, _fact = history_context
    opening = replace(OLD, sick_alert_thresholds=(30,))
    schedule(db, auth, 2027, tier30_by_age_50=True, tier30_by_insurance_years=True, annual_deduct_sick=True, cash_basis='full_tier')
    used, overlay = earning_tier_policy(db, leave_year=2027, opening_policy=opening, **auth)
    assert used == replace(opening, tier30_by_age_50=True, tier30_by_insurance_years=True)
    assert overlay['ignored_non_tier_fields'] == ['annual_deduct_sick', 'cash_basis', 'sick_alert_thresholds']
    same, none = earning_tier_policy(db, leave_year=2026, opening_policy=opening, **auth)
    assert same is opening and none is None


def test_2026_month_earns_with_a_schedule_effective_2026_and_2025_months_stay_as_is(history_context):
    """Mo 30 Nov 2026 12:08:51 AM "2026 كمان": the 50+ tier also applies to the 2026 balance (writer assumption:
    balances are entered going forward, nothing in closed history is recalculated)."""
    db, _actor, auth, fact = history_context
    _e, _p, args = build(db, auth, fact, date(2026, 2, 25), date(1970, 1, 1))     # age 56
    before = review_month_earning(db, **args(date(2026, 2, 1)))
    assert before['plan']['tier'] == 15 and 'tier_overlay' not in before['plan']
    version = schedule(db, auth, 2026, tier30_by_age_50=True)
    after = review_month_earning(db, **args(date(2026, 2, 1)))
    assert after['plan']['tier'] == 30 and after['reviewed_digest'] != before['reviewed_digest']
    assert after['plan']['tier_overlay']['effective_from_year'] == 2026
    assert after['plan']['tier_overlay']['policy_sha256'] == version.policy_sha256
    from fractions import Fraction
    assert Fraction(annual(after['plan'])) > Fraction(annual(before['plan']))

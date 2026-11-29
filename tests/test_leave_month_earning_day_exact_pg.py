"""Real monthly earning with the day-exact tier switch (Mo 30 Nov 2026 12:35:25 AM rule, 12:41:15 AM answer "1").

Months without a switch day are byte-identical to the whole-month rule (no marker). A month with a switch day carries the version
marker `tier_rule=day_exact_v1` and its day segments; receipts without the marker stay valid as posted. Synthetic data only."""
import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest
from sqlalchemy import select

from app.leave_manual_opening_groups import persist_manual_opening_group
from app.leave_month_earning import _verify_receipt, apply_month_earning, review_month_earning
from app.leave_opening_apply import apply_confirmed_opening, review_opening_apply
from app.leave_opening_source import confirm_opening_source, review_opening_source
from app.leave_policy_preview import LeavePolicy
from app.leave_policy_store import persist_policy_version
from app.models import Employee, EmployeeServicePeriod, LeaveMonthEarning, LeaveRegisterEntry, LeaveType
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


OFF = LeavePolicy(False, False, True, False, 'calendar', 'prorated', False, (90, 180))


def build(db, auth, fact, hire, baseline, birth=date(1990, 1, 1), policy_flags=None):
    employee = db.get(Employee, fact.employee_id)
    employee.hire_date = hire
    employee.birth_date = birth
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=hire))
    policy = persist_policy_version(db, policy=replace(OFF, **(policy_flags or {})), reason='Synthetic explicit', **auth)
    group, _ = persist_manual_opening_group(db, employee_id=employee.id, balances={c: Decimal(0) for c in ('A', 'W', 'H')},
        effective_start=baseline, reason='Synthetic baseline', **auth)
    review = review_opening_source(db, group_id=group.id, policy_id=policy.id, **auth)
    selected = confirm_opening_source(db, group_id=group.id, policy_id=policy.id, expected_previous_id=None,
        reviewed_source_sha256=review['source_sha256'], reason='Synthetic confirm', human_confirmed=True, **auth)
    kinds = {c: db.scalar(select(LeaveType.id).where(LeaveType.code == host))
             for c, host in {'A': 'annual', 'W': 'weekly_rest', 'H': 'official_holiday'}.items()}
    opening = review_opening_apply(db, selection_id=selected.id, type_map=kinds, **auth)
    apply_confirmed_opening(db, selection_id=selected.id, type_map=kinds, reviewed_apply_sha256=opening['apply_sha256'],
        human_confirmed=True, reason='Synthetic opening', **auth)
    for n in range(35):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=baseline + timedelta(days=n), code='', source='reviewed-return',
            recorded_by='synthetic'))
    db.flush()

    def mark(day, code):
        row = db.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id == employee.id,
            LeaveRegisterEntry.work_date == day))
        row.code = code
        db.flush()

    def args(month):
        months = [date(month.year, m, 1) for m in range(1, month.month + 1)]
        last = date(month.year + (month.month == 12), month.month % 12 + 1, 1) - timedelta(days=1)
        return dict(selection_id=selected.id, month_start=month, evaluated_on=last,
            current_insurance_years={(employee.id, m): None for m in months}, age_evaluation_dates={m: m for m in months}, **auth)
    return employee, args, mark


def annual(plan):
    return Fraction(plan['earned']['A'])


def test_15_may_hire_in_may_2027_splits_the_month_and_records_the_marker(history_context):
    db, _actor, auth, fact = history_context
    _e, args, _mark = build(db, auth, fact, date(2026, 5, 15), date(2027, 5, 1))
    plan = review_month_earning(db, **args(date(2027, 5, 1)))['plan']
    assert plan['tier_rule'] == 'day_exact_v1' and plan['tier_segments'] == [[15, 1, 14], [21, 15, 31]]
    assert plan['tier'] == 21                                                  # the whole-month tier earlier receipts recorded
    assert annual(plan) == Fraction(14, 31) * Fraction(15, 12) + Fraction(17, 31) * Fraction(21, 12)
    result = apply_month_earning(db, operation_id='c' * 64, reviewed_digest=review_month_earning(db, **args(date(2027, 5, 1)))['reviewed_digest'],
        human_confirmed=True, reason='Synthetic day exact', **args(date(2027, 5, 1)))
    assert result['held_annual'] is not None
    row = db.scalar(select(LeaveMonthEarning).where(LeaveMonthEarning.month_start == date(2027, 5, 1)))
    assert _verify_receipt(db, row)['ledger'] is not None
    assert json.loads(row.source_json)['tier_segments'] == [[15, 1, 14], [21, 15, 31]]


def test_months_without_a_switch_day_are_byte_identical_to_the_whole_month_rule(history_context):
    db, _actor, auth, fact = history_context
    _e, args, _mark = build(db, auth, fact, date(2026, 5, 15), date(2027, 4, 1))
    april = review_month_earning(db, **args(date(2027, 4, 1)))['plan']
    assert 'tier_rule' not in april and 'tier_segments' not in april
    assert april['tier'] == 15 and annual(april) == Fraction(15 * 30, 12 * 30)


def test_first_of_month_anniversary_has_no_marker(history_context):
    db, _actor, auth, fact = history_context
    _e, args, _mark = build(db, auth, fact, date(2026, 5, 1), date(2027, 5, 1))
    plan = review_month_earning(db, **args(date(2027, 5, 1)))['plan']
    assert 'tier_rule' not in plan and plan['tier'] == 21 and annual(plan) == Fraction(21 * 31, 12 * 31)


def test_unpaid_days_are_deducted_inside_their_own_segment(history_context):
    db, _actor, auth, fact = history_context
    _e, args, mark = build(db, auth, fact, date(2026, 5, 15), date(2027, 5, 1))
    mark(date(2027, 5, 5), 'U')                                                # before the switch
    mark(date(2027, 5, 20), 'U')                                               # after the switch
    plan = review_month_earning(db, **args(date(2027, 5, 1)))['plan']
    assert annual(plan) == Fraction(15 * 13 + 21 * 16, 12 * 31)


def test_age_50_switches_on_the_birthday_inside_the_month(history_context):
    db, _actor, auth, fact = history_context
    _e, args, _mark = build(db, auth, fact, date(2020, 1, 1), date(2026, 7, 1), birth=date(1976, 7, 10),
        policy_flags={'tier30_by_age_50': True})
    plan = review_month_earning(db, **args(date(2026, 7, 1)))['plan']
    assert plan['tier_segments'] == [[21, 1, 9], [30, 10, 31]]
    assert annual(plan) == Fraction(9, 31) * Fraction(21, 12) + Fraction(22, 31) * Fraction(30, 12)


def test_ten_years_of_service_switches_to_30_on_the_anniversary(history_context):
    db, _actor, auth, fact = history_context
    employee, args, _mark = build(db, auth, fact, date(2016, 5, 15), date(2026, 5, 1), policy_flags={'tier30_by_insurance_years': True})
    employee.prior_insurance_years = Decimal(0)
    db.flush()
    month = date(2026, 5, 1)
    plan = review_month_earning(db, **{**args(month), 'current_insurance_years': {(employee.id, date(2026, m, 1)): Decimal(0) for m in range(1, 6)}})['plan']
    assert plan['tier_segments'] == [[21, 1, 14], [30, 15, 31]]
    assert annual(plan) == Fraction(14, 31) * Fraction(21, 12) + Fraction(17, 31) * Fraction(30, 12)


def test_the_reviewed_digest_covers_the_segments(history_context):
    db, _actor, auth, fact = history_context
    _e, args, _mark = build(db, auth, fact, date(2026, 5, 15), date(2027, 5, 1))
    review = review_month_earning(db, **args(date(2027, 5, 1)))
    with pytest.raises(ValueError):
        apply_month_earning(db, operation_id='d' * 64, reviewed_digest='0' * 64, human_confirmed=True,
            reason='Synthetic stale', **args(date(2027, 5, 1)))
    assert review['reviewed_digest'] != '0' * 64

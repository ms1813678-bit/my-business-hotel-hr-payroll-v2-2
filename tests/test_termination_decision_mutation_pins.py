"""Pins for termination-decision rules that a mutation pass found unprotected (test only, no app change)."""
import json
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.leave_termination_decision import (
    ACTION, ENTITY, basis_for, decide_days, entity_key, existing_operation, latest_decision, ledger_entries_after,
    payroll_choices, record_decision)
from app.models import AuditLog, Employee, LeaveBalanceTransaction, LeaveRecord, LeaveType, PayrollItem, PayrollRun
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401

OK_BONUS = Decimal('0')


def item(**over):
    base = dict(id=1, employee_id=11, employee_code_snapshot='SYN-1', salary_basis=Decimal('3000'),
        performance_bonus=Decimal('0'))
    return SimpleNamespace(**{**base, **over})


def lookup(row):
    return SimpleNamespace(get=lambda *a, **k: row)


EMPLOYEE = SimpleNamespace(id=11, code='SYN-1')


# (4) payroll basis amounts: finite, non-negative Decimals only
def test_basis_amounts_must_be_finite_nonnegative_decimals():
    assert basis_for(lookup(item()), EMPLOYEE, 1).salary_basis == Decimal('3000')
    assert basis_for(lookup(item(salary_basis=Decimal('0'))), EMPLOYEE, 1) is not None       # zero is allowed
    assert basis_for(lookup(item()), EMPLOYEE, None) is None
    bad = (Decimal('-0.01'), Decimal('NaN'), Decimal('Infinity'), Decimal('-Infinity'), 3000, 3000.0, '3000', None)
    for value in bad:
        with pytest.raises(ValueError):
            basis_for(lookup(item(salary_basis=value)), EMPLOYEE, 1)
        with pytest.raises(ValueError):
            basis_for(lookup(item(performance_bonus=value)), EMPLOYEE, 1)


def test_basis_missing_item_other_employee_or_code_is_refused():
    for row in (None, item(employee_id=12), item(employee_code_snapshot='SYN-OTHER')):
        with pytest.raises(ValueError):
            basis_for(lookup(row), EMPLOYEE, 1)


# (6) operation id and reason bounds. Both checks run before any database read, so db=None proves the order.
def call(operation_id, reason):
    return record_decision(None, selection_id='s', employee=EMPLOYEE, end=date(2026, 12, 31), mode='none', days_text='',
        payroll_item_id=None, reason=reason, actor='a', operation_id=operation_id, previous_operation_id=None,
        reviewed_evidence_sha256='x', reviewed_cap='0', identity={}, reviewed_basis_sha256='y')


def test_operation_id_must_be_exactly_64_lowercase_hex():
    good = 'a' * 64
    for bad in ('a' * 63, 'a' * 65, '', 'g' * 64, 'A' * 64, 'a' * 63 + ' ', ('a' * 32 + '-') * 2):
        with pytest.raises(ValueError, match='One-time operation id required'):
            call(bad, 'Synthetic reason')
    with pytest.raises(AttributeError):          # passed both checks, then touched the (absent) database
        call(good, 'Synthetic reason')


def test_reason_is_required_stripped_and_at_most_1000_characters():
    for bad in (None, '', '   ', 'x' * 1001, ' ' + 'x' * 1001):
        with pytest.raises(ValueError, match='Explicit bounded reason required'):
            call('a' * 64, bad)
    with pytest.raises(AttributeError):          # exactly 1000 passes the reason check
        call('a' * 64, 'x' * 1000)
    with pytest.raises(AttributeError):          # surrounding spaces are stripped before the limit
        call('a' * 64, '  ' + 'x' * 1000 + '  ')
    with pytest.raises(ValueError, match='One-time operation id required'):   # reason is checked first, then the id
        call('bad', 'x' * 1000)


# (1) ledger entries dated after the final work day: stubs for the integer fallbacks
def test_ledger_entries_after_returns_integer_zero_when_no_annual_type_or_no_count():
    none_annual = SimpleNamespace(scalar=lambda stmt: None)
    assert ledger_entries_after(none_annual, 1, date(2026, 12, 31)) == 0
    answers = iter([SimpleNamespace(id=5), None])
    zero_count = SimpleNamespace(scalar=lambda stmt: next(answers))
    out = ledger_entries_after(zero_count, 1, date(2026, 12, 31))
    assert out == 0 and type(out) is int
    answers = iter([SimpleNamespace(id=5), 3])
    out = ledger_entries_after(SimpleNamespace(scalar=lambda stmt: next(answers)), 1, date(2026, 12, 31))
    assert out == 3 and type(out) is int


def ledger(employee_id, kind_id, **extra):
    return LeaveBalanceTransaction(employee_id=employee_id, leave_type_id=kind_id, transaction_type='adjustment',
        days_delta=Decimal('1'), reason='Synthetic', created_by='synthetic', **extra)


def released(day, key):
    return dict(source_operation_key=key, source_digest='d' * 64, earning_year=2026, released_on=day)


def test_ledger_entries_after_counts_leave_start_or_release_after_the_end_only(history_context):
    db, _account, _auth, fact = history_context
    end = date(2026, 12, 31)
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    other = db.scalar(select(LeaveType).where(LeaveType.code != 'annual'))
    mine = fact.employee_id
    assert ledger_entries_after(db, mine, end) == 0
    stranger = Employee(code='SYN-OTHER', full_name='Synthetic other', department_id=db.get(Employee, mine).department_id,
        position='Synthetic', hire_date=date(2025, 1, 1), status='active', basic_salary=Decimal(1), daily_hours=Decimal(8))
    db.add(stranger); db.flush()

    def record(employee_id, kind_id, start):
        row = LeaveRecord(employee_id=employee_id, leave_type_id=kind_id, start_date=start, end_date=start,
            calendar_days=1, charged_days=Decimal('1'), reason='Synthetic', status='confirmed', created_by='synthetic')
        db.add(row); db.flush()
        return row.id
    # equal to the end is not after it (leave start and release day)
    db.add(ledger(mine, annual.id, leave_record_id=record(mine, annual.id, end)))
    db.add(ledger(mine, annual.id, **released(end, 'syn-equal')))
    db.flush()
    assert ledger_entries_after(db, mine, end) == 0
    db.add(ledger(mine, annual.id, leave_record_id=record(mine, annual.id, end + timedelta(days=1))))   # start after
    db.flush()
    assert ledger_entries_after(db, mine, end) == 1
    db.add(ledger(mine, annual.id, **released(end + timedelta(days=1), 'syn-after')))                    # release after
    db.flush()
    assert ledger_entries_after(db, mine, end) == 2
    db.add(ledger(stranger.id, annual.id, **released(end + timedelta(days=9), 'syn-stranger')))          # other employee
    db.add(ledger(mine, other.id, **released(end + timedelta(days=9), 'syn-other-type')))                # other leave type
    db.flush()
    assert ledger_entries_after(db, mine, end) == 2
    assert ledger_entries_after(db, mine, end + timedelta(days=1)) == 0       # both are now equal or earlier


# (2) negative or zero cap
def test_negative_cap_is_zero_for_every_mode():
    for cap in (Fraction(-1, 2), Fraction(-1), Fraction(-3)):
        assert decide_days('all', '', cap) == 0 and decide_days('none', '', cap) == 0
        for days in ('1', '0.01', '1/3'):
            with pytest.raises(ValueError):
                decide_days('days', days, cap)
    assert decide_days('all', '', Fraction(0)) == 0
    with pytest.raises(ValueError):
        decide_days('days', '0.01', Fraction(0))
    with pytest.raises(ValueError):                                              # plain ints are not exact days
        decide_days('all', '', 0)


# (3) and (5) audit lookups
def audit(db, employee_id, end, payload, **over):
    row = AuditLog(actor=over.pop('actor', 'syn-admin'), action=over.pop('action', ACTION),
        entity_type=over.pop('entity_type', ENTITY), entity_id=entity_key(employee_id, end), old_value=None,
        new_value=json.dumps(payload), reason=over.pop('reason', 'Synthetic reason'))
    db.add(row); db.flush()
    return row


def test_existing_operation_matches_exact_id_inside_its_own_employee_and_end(history_context):
    db, _account, _auth, fact = history_context
    mine, end = fact.employee_id, date(2026, 12, 31)
    op = 'a' * 64
    audit(db, mine, end, {'operation_id': 'b' * 64, 'supersedes': op, 'days': '1'})        # mentioned, not the operation
    assert existing_operation(db, mine, end, op) is None
    audit(db, mine + 1000, end, {'operation_id': op, 'days': '1'})                          # other employee
    audit(db, mine, end + timedelta(days=1), {'operation_id': op, 'days': '1'})             # other final end
    audit(db, mine, end, {'operation_id': op, 'days': '1'}, action='other_action')          # other action
    audit(db, mine, end, {'operation_id': op, 'days': '1'}, entity_type='other_entity')     # other entity
    assert existing_operation(db, mine, end, op) is None
    audit(db, mine, end, {'operation_id': op, 'days': '2'})
    found = existing_operation(db, mine, end, op)
    assert found == {'operation_id': op, 'days': '2'}
    assert existing_operation(db, mine, end, 'c' * 64) is None


def test_latest_decision_is_the_highest_audit_row_of_this_employee_and_end(history_context):
    db, _account, _auth, fact = history_context
    mine, end = fact.employee_id, date(2026, 12, 31)
    assert latest_decision(db, mine, end) is None
    audit(db, mine, end, {'operation_id': '1' * 64, 'days': '1'}, actor='first', reason='first reason')
    last = audit(db, mine, end, {'operation_id': '2' * 64, 'days': '5/2'}, actor='second', reason='second reason')
    audit(db, mine + 1000, end, {'operation_id': '3' * 64, 'days': '9'})                    # other employee, later id
    audit(db, mine, end + timedelta(days=1), {'operation_id': '4' * 64, 'days': '9'})       # other end, later id
    audit(db, mine, end, {'operation_id': '5' * 64, 'days': '9'}, action='other_action')    # other action, later id
    got = latest_decision(db, mine, end)
    assert got['operation_id'] == '2' * 64 and got['days'] == '5/2'
    assert got['recorded_by'] == 'second' and got['reason'] == 'second reason' and got['recorded_at'] == last.created_at
    assert got['display_days'] == '2.50'


# (2) a cap between 0 and 1 is a real cap, not zero
def test_fractional_cap_below_one_is_kept():
    for cap in (Fraction(1, 2), Fraction(1, 3), Fraction(9, 10)):
        assert decide_days('all', '', cap) == cap
        assert decide_days('days', '1/3', Fraction(1, 2)) == Fraction(1, 3)
    assert decide_days('days', '0.5', Fraction(1, 2)) == Fraction(1, 2)
    with pytest.raises(ValueError):
        decide_days('days', '0.6', Fraction(1, 2))


# (1) the outer join links a ledger row to ITS OWN leave record only
def test_ledger_entries_after_ignores_a_post_end_leave_linked_to_another_ledger_row(history_context):
    db, _account, _auth, fact = history_context
    end, mine = date(2026, 12, 31), fact.employee_id
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))

    def record(start):
        row = LeaveRecord(employee_id=mine, leave_type_id=annual.id, start_date=start, end_date=start, calendar_days=1,
            charged_days=Decimal('1'), reason='Synthetic', status='confirmed', created_by='synthetic')
        db.add(row); db.flush()
        return row.id
    early, late = record(end - timedelta(days=5)), record(end + timedelta(days=5))
    db.add(ledger(mine, annual.id, leave_record_id=early))        # linked to the early record only
    db.add(ledger(mine, annual.id))                                 # linked to no record
    db.flush()
    assert ledger_entries_after(db, mine, end) == 0                 # the late record belongs to no ledger row
    db.add(ledger(mine, annual.id, leave_record_id=late))
    db.flush()
    assert ledger_entries_after(db, mine, end) == 1


# (3) payroll_choices: this employee only, joined to runs, newest first, at most 24
def add_item(db, employee, index):
    run = PayrollRun(period_start=date(2020, 1, 1) + timedelta(days=31 * index), period_end=date(2020, 1, 28) + timedelta(days=31 * index),
        pay_date=date(2020, 1, 28) + timedelta(days=31 * index), status='draft', created_by='synthetic')
    db.add(run); db.flush()
    row = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
        employee_name_snapshot=employee.full_name, department_name_snapshot='Synthetic', position_snapshot='Synthetic',
        salary_basis=Decimal('3000.00'), base_salary=Decimal('3000.00'), daily_hours=Decimal(8))
    db.add(row); db.flush()
    return row


def test_payroll_choices_is_this_employee_joined_to_runs_newest_first_capped_at_24(history_context):
    db, _account, _auth, fact = history_context
    mine = db.get(Employee, fact.employee_id)
    stranger = Employee(code='SYN-OTHER', full_name='Synthetic other', department_id=mine.department_id,
        position='Synthetic', hire_date=date(2025, 1, 1), status='active', basic_salary=Decimal(1), daily_hours=Decimal(8))
    db.add(stranger); db.flush()
    for index in range(24):
        add_item(db, mine, index)
    for index in range(24, 30):                                   # newer items of another employee
        add_item(db, stranger, index)
    db.flush()
    rows = payroll_choices(db, mine.id)
    assert len(rows) == 24
    assert all(item.employee_id == mine.id and run.id == item.payroll_run_id for item, run in rows)
    starts = [run.period_start for _item, run in rows]
    assert starts == sorted(starts, reverse=True)
    add_item(db, mine, 30)                                        # a 25th item pushes the oldest out
    db.flush()
    rows = payroll_choices(db, mine.id)
    assert len(rows) == 24
    assert rows[0][1].period_start == date(2020, 1, 1) + timedelta(days=31 * 30)
    assert min(run.period_start for _i, run in rows) == date(2020, 1, 1) + timedelta(days=31)
    assert payroll_choices(db, stranger.id)[0][0].employee_id == stranger.id

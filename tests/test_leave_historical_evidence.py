import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.leave_historical_evidence import HistoricalLeaveFact, prepare_historical_evidence
from app.models import (
    Department,
    Employee,
    LeaveBalanceTransaction,
    LeaveHistoricalEvidencePreparation,
)
from tests.test_department_workbook_store import context  # noqa: F401


@pytest.fixture
def history_context(context):  # noqa: F811
    db, account, _session, auth, _row, _payload = context
    # Reused when it already exists: two fixtures in one run would otherwise create the same department and
    # fail on the unique name, which is what kept D7 from running at all (review, 9 Dec 2026).
    department = db.scalar(select(Department).where(Department.name == 'Synthetic historical department'))
    if department is None:
        department = Department(name='Synthetic historical department', active=True)
        db.add(department); db.flush()
    employee = db.scalar(select(Employee).where(Employee.code == 'SYN-HISTORY'))
    if employee is None:
        employee = Employee(code='SYN-HISTORY', full_name='Synthetic only', department_id=department.id,
            position='Synthetic', hire_date=date(2025, 1, 1), status='active', basic_salary=Decimal(1),
            daily_hours=Decimal(8))
        db.add(employee); db.flush()
    fact = HistoricalLeaveFact(employee.id, 'A', 'debt_carry', Decimal('-0.12345678901234567890123456789'),
        date(2026, 1, 1), date(2026, 12, 31), 'Synthetic', 'E2', 'Synthetic source review')
    return db, account, auth, fact


def test_the_security_purge_takes_the_employees_with_the_departments():
    """A purge that empties departments and leaves employees behind makes every later fixture fail on a foreign key.

    Twelve tests on b53230c6 failed in setup with employees_department_id_fkey, and the fixture that copies a
    department from an existing employee is the one that broke (Main, 10 Dec 2026). The purge list has to carry
    employees, and it has to name them before the departments they point at.
    """
    from tests.test_g5t_restore_security_real_pg import TABLES
    assert 'employees' in TABLES, 'the purge leaves employees pointing at removed departments'
    assert TABLES.index('employees') < TABLES.index('departments'), 'rows that point at departments go first'


def test_the_prior_year_fixture_builds_its_own_department():
    """It used to copy department_id off the history employee, which made it depend on a row another file can remove."""
    import inspect
    from tests.test_leave_completed_year_source import prior_year
    source = inspect.getsource(prior_year.__wrapped__ if hasattr(prior_year, '__wrapped__') else prior_year)
    assert 'base.department_id' not in source, 'the fixture copies a department from another employee again'
    assert 'Department(' in source, 'the fixture no longer creates the department it needs'


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_exact_proposal_replay_and_rollback_without_ledger_effect(history_context):
    db, _account, auth, fact = history_context
    before = count(db, LeaveHistoricalEvidencePreparation)
    ledger = count(db, LeaveBalanceTransaction)
    with db.begin_nested() as tx:
        args = dict(source_bytes=b'synthetic-only-source', source_label='synthetic.xlsx', facts=(fact,), **auth)
        row = prepare_historical_evidence(db, **args)
        assert row.id == prepare_historical_evidence(db, **args).id
        proposal = json.loads(row.proposal_json)
        assert proposal['entries'][0]['days'] == '-0.12345678901234567890123456789'
        assert proposal['requires_human_review'] and not proposal['applied']
        assert count(db, LeaveHistoricalEvidencePreparation) == before + 1
        assert count(db, LeaveBalanceTransaction) == ledger
        tx.rollback()
    assert count(db, LeaveHistoricalEvidencePreparation) == before


@pytest.mark.parametrize('change', [ {'kind': 'opening'}, {'kind': 'carry_grant'}, {'days': Decimal('NaN')},
    {'effective_through': date(2025, 1, 1)}, {'source_cell': ''}, {'employee_id': 2147483647}])
def test_invalid_evidence_has_no_partial_proposal(history_context, change):
    db, _account, auth, fact = history_context
    before = count(db, LeaveHistoricalEvidencePreparation)
    with pytest.raises(ValueError):
        prepare_historical_evidence(db, source_bytes=b'synthetic', source_label='source', facts=(replace(fact, **change),), **auth)
    assert count(db, LeaveHistoricalEvidencePreparation) == before


def test_replay_rechecks_current_hr_and_changed_window_is_separate(history_context):
    db, account, auth, fact = history_context
    args = dict(source_bytes=b'synthetic', source_label='source', facts=(fact,), **auth)
    first = prepare_historical_evidence(db, **args)
    second = prepare_historical_evidence(db, **{**args, 'facts': (replace(fact, effective_through=date(2027, 1, 1)),)})
    assert first.id != second.id
    account.role = 'assistant_manager'; db.flush()
    with pytest.raises(ValueError):
        prepare_historical_evidence(db, **args)


def test_duplicate_coordinates_and_overlaps_refused(history_context):
    db, _account, auth, fact = history_context
    with pytest.raises(ValueError, match='Duplicate'):
        prepare_historical_evidence(db, source_bytes=b'synthetic', source_label='source', facts=(fact, fact), **auth)
    with pytest.raises(ValueError, match='Overlapping'):
        prepare_historical_evidence(db, source_bytes=b'synthetic', source_label='source',
            facts=(fact, replace(fact, source_cell='E3')), **auth)

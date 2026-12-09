"""A new deduction above the days available is HR's explicit decision, and only that case asks for one.

Main, 9 Dec 2026: two kinds of negative balance. A new deduction above what is available needs the warning, a mandatory
reason and an audit row; a negative produced by reversing or adjusting days already recorded never asks for approval.
"""
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db import SessionLocal, engine
from app.leave_workflow import OverdraftApprovalRequired, add_balance_entry, cancel_leave, confirm_leave, leave_balance
from app.models import AuditLog, Department, Employee, LeaveBalanceTransaction, LeaveRecord, LeaveType

pytestmark = [
    pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='Needs PostgreSQL.'),
    pytest.mark.skipif(
        'test' not in str(engine.url.database or '').lower() and 'synthetic' not in str(engine.url.database or '').lower(),
        reason='Refusing to create fixtures outside a scratch test database.'),
]
IDENTITY = dict(actor_id=1, session_id='overdraft', session_version=1, expected_epoch=None)


def _draft(db, *, opening, charged, tag):
    dept = Department(name='OD ' + tag, active=True)
    kind = LeaveType(code='od' + tag, name_ar='x', name_en='x', is_paid=True, tracks_balance=True, active=True)
    db.add_all([dept, kind]); db.flush()
    emp = Employee(code='OD-' + tag, full_name='Overdraft Synthetic', department_id=dept.id, position='t',
                   hire_date=date(2024, 1, 1), status='active', basic_salary=Decimal('5000'), daily_hours=Decimal('8'))
    db.add(emp); db.flush()
    if opening is not None:
        add_balance_entry(db, employee_id=emp.id, leave_type=kind, transaction_type='opening',
                          days_delta=Decimal(opening), reason='Synthetic opening', actor='synthetic')
    record = LeaveRecord(employee_id=emp.id, leave_type_id=kind.id, start_date=date(2026, 3, 2),
                         end_date=date(2026, 3, 2), calendar_days=1, charged_days=Decimal(charged),
                         reason='سفر', status='draft', created_by='synthetic')
    db.add(record); db.flush()
    return emp, kind, record


def test_a_new_deduction_above_the_available_days_is_refused_until_hr_approves_it():
    tag = uuid4().hex[:8]
    with SessionLocal.begin() as db:
        emp, kind, record = _draft(db, opening='1', charged='3', tag=tag)
        with pytest.raises(OverdraftApprovalRequired) as refusal:
            confirm_leave(db, record, 'synthetic', identity=IDENTITY)
        assert refusal.value.needed == Decimal('3') and refusal.value.available == Decimal('1')
        assert record.status == 'draft'
        assert db.scalars(select(LeaveBalanceTransaction).where(
            LeaveBalanceTransaction.employee_id == emp.id,
            LeaveBalanceTransaction.transaction_type == 'leave_use')).all() == []
        confirm_leave(db, record, 'synthetic', identity=IDENTITY,
                      overdraft_approval=dict(reason='HR approved three days against one', approved_by='hr_head'))
        assert record.status == 'confirmed'
        assert leave_balance(db, emp.id, kind.id) == Decimal('-2')
        audit = db.scalars(select(AuditLog).where(AuditLog.action == 'leave_overdraft_approved',
                                                  AuditLog.entity_id == str(record.id))).one()
        assert audit.actor == 'hr_head' and 'available=1' in audit.old_value and 'deducted=3' in audit.old_value
        assert 'balance_after=-2' in audit.new_value and audit.reason == 'HR approved three days against one'


def test_an_approval_without_a_reason_is_refused():
    tag = uuid4().hex[:8]
    with SessionLocal.begin() as db:
        _emp, _kind, record = _draft(db, opening=None, charged='1', tag=tag)
        with pytest.raises(ValueError, match='reason is required'):
            confirm_leave(db, record, 'synthetic', identity=IDENTITY,
                          overdraft_approval=dict(reason='   ', approved_by='hr_head'))
        assert record.status == 'draft'


def test_a_negative_from_reversing_recorded_days_never_asks_for_approval():
    tag = uuid4().hex[:8]
    with SessionLocal.begin() as db:
        emp, kind, record = _draft(db, opening='2', charged='2', tag=tag)
        confirm_leave(db, record, 'synthetic', identity=IDENTITY)
        assert leave_balance(db, emp.id, kind.id) == Decimal('0')
        cancel_leave(db, record, 'synthetic', 'Synthetic cancel')
        assert leave_balance(db, emp.id, kind.id) == Decimal('2')
        add_balance_entry(db, employee_id=emp.id, leave_type=kind, transaction_type='adjustment',
                          days_delta=Decimal('-5'), reason='Synthetic negative correction', actor='synthetic')
        assert leave_balance(db, emp.id, kind.id) == Decimal('-3')
        assert db.scalars(select(AuditLog).where(AuditLog.action == 'leave_overdraft_approved',
                                                 AuditLog.entity_id == str(record.id))).all() == []

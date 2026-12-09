"""A leave type a record already uses cannot be deleted.

The database refuses it (leave_records.leave_type_id is a RESTRICT foreign key), which is why the leave sheet never has to
cope with a draft whose type vanished. Proved here on PostgreSQL rather than by a screen-level guard that could never run.
"""
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.db import SessionLocal, engine
from app.models import Department, Employee, LeaveRecord, LeaveType

pytestmark = [
    pytest.mark.skipif(engine.dialect.name != 'postgresql', reason='Needs PostgreSQL foreign keys.'),
    pytest.mark.skipif(
        'test' not in str(engine.url.database or '').lower() and 'synthetic' not in str(engine.url.database or '').lower(),
        reason='Refusing to create fixtures outside a scratch test database.'),
]


def test_deleting_a_leave_type_a_record_uses_is_refused_by_the_database():
    tag = uuid4().hex[:8]
    with SessionLocal.begin() as db:
        dept = Department(name='FK ' + tag, active=True)
        kind = LeaveType(code='fk' + tag, name_ar='x', name_en='x', is_paid=True, tracks_balance=True, active=True)
        db.add_all([dept, kind]); db.flush()
        emp = Employee(code='FK-' + tag, full_name='FK Synthetic', department_id=dept.id, position='t',
                       hire_date=date(2024, 1, 1), status='active', basic_salary=Decimal('5000'), daily_hours=Decimal('8'))
        db.add(emp); db.flush()
        db.add(LeaveRecord(employee_id=emp.id, leave_type_id=kind.id, start_date=date(2026, 12, 10),
                           end_date=date(2026, 12, 10), calendar_days=1, charged_days=Decimal('1'),
                           reason='fk', status='draft', created_by='t'))
        db.flush()
        kind_id, emp_id, dept_id = kind.id, emp.id, dept.id

    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as db:
            db.execute(delete(LeaveType).where(LeaveType.id == kind_id))

    with SessionLocal.begin() as db:
        assert db.get(LeaveType, kind_id) is not None
        db.delete(db.get(LeaveRecord, db.scalar(
            __import__('sqlalchemy').select(LeaveRecord.id).where(LeaveRecord.employee_id == emp_id))))
        db.flush()
        db.delete(db.get(Employee, emp_id)); db.flush()
        db.delete(db.get(LeaveType, kind_id)); db.flush()
        db.delete(db.get(Department, dept_id))

"""H4 exit: once an opening is applied, a replacement source is refused, and the reviewed exact adjustment is the
way out. Runs on its own migrated schema so its commits never touch the shared fixture database."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.leave_exact_adjustment import (
    ExactAdjustment, adjustment_evidence_digest, apply_reviewed_exact_adjustment)
from app.leave_historical_evidence import HistoricalLeaveFact
from app.leave_opening_apply import apply_confirmed_opening, review_opening_apply
from app.leave_workflow import leave_balance
from app.models import AdminAccount, AdminSession, Department, Employee
from app.restore_lock import read_restore_epoch
from tests.test_leave_opening_apply import EXACT, confirmed, make_types
from tests.test_leave_precision_migration import migrate, precision_schema  # noqa: F401


def test_applied_opening_has_a_reviewed_adjustment_exit(precision_schema):  # noqa: F811
    with precision_schema.begin() as connection:
        migrate(connection, 'head')
    with Session(precision_schema) as db:
        actor = AdminAccount(username='synthetic-exit-hr', password_hash='not-a-login',
                             role='system_admin', active=True, session_version=0)
        db.add(actor)
        db.flush()
        db.add(AdminSession(id='synthetic-exit-session', admin_account_id=actor.id))
        db.flush()
        auth = {'actor_id': actor.id, 'session_id': 'synthetic-exit-session',
                'session_version': actor.session_version, 'expected_epoch': read_restore_epoch(db)}
        department = Department(name='Synthetic exit department', active=True)
        db.add(department)
        db.flush()
        employee = Employee(code='SYN-EXIT', full_name='Synthetic only', department_id=department.id,
                            position='Synthetic', hire_date=date(2025, 1, 1), status='active',
                            basic_salary=Decimal(1), daily_hours=Decimal(8))
        db.add(employee)
        db.flush()
        fact = HistoricalLeaveFact(employee.id, 'A', 'debt_carry', Decimal('-0.1'), date(2026, 1, 1),
                                   date(2026, 12, 31), 'Synthetic', 'E2', 'Synthetic source review')
        types = make_types(db)
        selection = confirmed(db, fact, auth)
        review = review_opening_apply(db, selection_id=selection.id, type_map=types, **auth)
        receipt = apply_confirmed_opening(db, selection_id=selection.id, type_map=types,
            reviewed_apply_sha256=review['apply_sha256'], reason='Synthetic apply', human_confirmed=True, **auth)
        args = dict(selection_id=selection.id, type_map=types, reviewed_apply_sha256=review['apply_sha256'],
                    reason='Synthetic apply', human_confirmed=True, **auth)
        employee_id = employee.id
        db.commit()

        proposal = ExactAdjustment(employee_id=employee_id, leave_type_id=types['A'], days_delta=Decimal('-1.5'),
            reason='Synthetic correction', operation_key='synthetic-exit-op-1', earning_year=2026,
            released_on=date(2026, 6, 1))
        with Session(precision_schema) as review_db:
            digest = adjustment_evidence_digest(review_db, proposal)
        apply_reviewed_exact_adjustment(precision_schema, proposal=proposal, actor_id=auth['actor_id'],
            session_id='synthetic-exit-session', session_version=0, reviewed_digest=digest)
        db.expire_all()
        assert leave_balance(db, employee_id, types['A']) == Decimal(EXACT) - Decimal('1.5')
        assert apply_confirmed_opening(db, **args)['replayed'] is True

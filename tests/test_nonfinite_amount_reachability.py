"""On real PostgreSQL: a non-finite or huge advance amount stops in Python, not in the database.

The rule, decided 10 Dec 2026 (Main): the refusal belongs to the layer that can say what is wrong in a sentence. A
NumericValueOutOfRange from the column reaches the clerk as a failure page, so every one of these four is refused by
exact_amount before the row is built, with the request_amount code the route already reports. This used to be a
characterization of the old split (Infinity and 1E400 reached the database, NaN raised InvalidOperation); that split
was the defect, and the guard now covers all four. Synthetic employee, nothing committed.
"""
import datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app import advance_workflow
from app.models import AdvanceRequest, Employee
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401


class _Day(datetime.date):
    @classmethod
    def today(cls):
        return cls(2026, 11, 20)


def _create(db, employee_id, amount, kind='installment'):
    return advance_workflow.create_advance(db, employee_id=employee_id, request_date=datetime.date(2026, 11, 20),
        amount=amount, reason='synthetic', advance_type=kind, actor='tester')


@pytest.mark.parametrize('text', ['Infinity', 'NaN', 'sNaN', '1E400'])
def test_installment_advance_nonfinite_or_huge_never_persists_on_postgres(history_context, monkeypatch, text):  # noqa: F811
    db, _actor, _auth, fact = history_context
    monkeypatch.setattr(advance_workflow, 'date', _Day)
    monkeypatch.setattr(advance_workflow, 'today_cairo', lambda: datetime.date(2026, 11, 20))  # pin the clock: the month check reads it
    employee = db.get(Employee, fact.employee_id)
    employee.status = 'active'
    db.flush()
    before = db.scalar(select(func.count()).select_from(AdvanceRequest))
    amount = Decimal(text)
    # Every one of the four is refused before the row is built, so the database is never asked.
    message = None
    try:
        with db.begin_nested():
            _create(db, employee.id, amount)
            db.flush()
        outcome = 'persisted'
    except SQLAlchemyError as exc:
        outcome = 'database:' + type(exc.orig).__name__ if getattr(exc, 'orig', None) else 'database:' + type(exc).__name__
    except (ValueError, ArithmeticError) as exc:
        outcome = 'python:' + type(exc).__name__
        message = str(exc)
    assert outcome == 'python:AdvanceError', outcome
    assert message == {'Infinity': 'Enter a finite amount.', 'NaN': 'Enter a finite amount.',
                       'sNaN': 'Enter a finite amount.',
                       '1E400': 'The amount is above the largest amount the program accepts.'}[text]
    assert db.scalar(select(func.count()).select_from(AdvanceRequest)) == before

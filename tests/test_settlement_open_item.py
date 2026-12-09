"""Review D10: an entry that is neither deducted nor carried by a debt holds the settlement.

Mo's case (9 Dec 2026, through Main): basic 4,000, a 2,000 sanction, a 5,000 advance. The pay could not take it all,
the debt said 3,000, and an entry of 2,000 stayed open. The settlement finalized because only debts were counted, so
the books closed while money was still owed.
"""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base
from app.employee_debts import settlement_can_finalize
from app.models import Department, Employee, StaffAction


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)  # the way production runs
    with factory() as session:
        dep = Department(name="Reception")
        session.add(dep)
        session.flush()
        session.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                             basic_salary=D("4000"), daily_hours=D("8"),
                             sync_uid="22222222-2222-4222-8222-222222222222"))
        session.flush()
        yield session


def _entry(db, **kwargs):
    values = dict(employee_id=1, kind="sanction", category="discipline", title="Absence", is_financial=True,
                  amount=D("2000"), payroll_month=date(2026, 11, 1), reason="r", status="approved",
                  created_by="hr", approved_by="hr", approved_at=datetime.utcnow())
    values.update(kwargs)
    action = StaffAction(**values)
    db.add(action)
    db.flush()
    return action


def test_an_entry_no_pay_took_and_no_debt_carried_holds_the_settlement(db):
    _entry(db)
    assert settlement_can_finalize(db, 1) is False, (
        "a 2,000 sanction is still owed and no debt carries it, so the settlement must not finalize")


def test_an_entry_the_pay_deducted_does_not_hold_the_settlement(db):
    _entry(db, payroll_applied_at=datetime.utcnow())
    assert settlement_can_finalize(db, 1) is True


def test_an_entry_carried_by_a_debt_does_not_hold_the_settlement(db):
    _entry(db, settled_by_debt_at=datetime.utcnow(), debt_id=None)
    assert settlement_can_finalize(db, 1) is True, (
        "the debt is the instrument that carries this money; once the entry is marked settled by it, the settlement "
        "is no longer held by the entry")


def test_a_cancelled_entry_does_not_hold_the_settlement(db):
    _entry(db, status="cancelled")
    assert settlement_can_finalize(db, 1) is True

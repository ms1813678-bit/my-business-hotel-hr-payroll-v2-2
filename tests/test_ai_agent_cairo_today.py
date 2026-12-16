"""AI-path defaults for "today" use the Cairo calendar day, not the server's (stored dates)."""
from datetime import date as real_date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.ai_agent as ai
import app.open_month as open_month
from app.db import Base
from app.models import (AdvanceRequest, Department, Employee, EmployeeChange, EmployeeCodeCounter,
                        EmployeeServicePeriod, PayrollRun)


class ForbiddenServerDate(real_date):
    @classmethod
    def today(cls):
        raise AssertionError("the server date must not be used")


def _freeze(monkeypatch, year, month, day, hour, minute):
    instant = datetime(year, month, day, hour, minute, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(open_month, "datetime", FrozenDateTime)
    monkeypatch.setattr(ai, "date", ForbiddenServerDate)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False, autocommit=False)() as session:
        dept = Department(name="AI Cairo dept", active=True)
        session.add_all([dept, EmployeeCodeCounter(id=1, last_number=0)])
        session.flush()
        employee = Employee(code="MY-TEST-AICAIRO-1", full_name="Synthetic AI Cairo", department_id=dept.id,
                            position="P", hire_date=real_date(2024, 1, 1), status="active",
                            basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        session.add(employee)
        session.flush()
        session.add(EmployeeServicePeriod(employee_id=employee.id, start_date=real_date(2024, 1, 1)))
        session.commit()
        session.employee_id, session.dept_id = employee.id, dept.id
        yield session


def test_archive_stores_the_cairo_day(db, monkeypatch):
    _freeze(monkeypatch, 2026, 11, 30, 22, 30)  # 1 Dec in Cairo
    ai.execute_plan({"action": "archive_employee", "employee_id": db.employee_id, "reason": "synthetic"},
                    "tester", db=db)
    assert db.scalar(select(EmployeeServicePeriod)).end_date == real_date(2026, 12, 1)


def test_rehire_default_hire_date_is_the_cairo_day(db, monkeypatch):
    _freeze(monkeypatch, 2026, 11, 30, 22, 30)
    ai.execute_plan({"action": "archive_employee", "employee_id": db.employee_id, "reason": "synthetic"},
                    "tester", db=db)
    period = db.scalar(select(EmployeeServicePeriod))
    period.end_date = real_date(2026, 11, 20)
    db.flush()
    ai.execute_plan({"action": "rehire_employee", "employee_id": db.employee_id, "reason": "synthetic"},
                    "tester", db=db)
    assert db.get(Employee, db.employee_id).hire_date == real_date(2026, 12, 1)


def test_edit_default_effective_date_is_the_cairo_day(db, monkeypatch):
    _freeze(monkeypatch, 2026, 11, 30, 22, 30)
    ai.execute_plan({"action": "edit_employee", "employee_id": db.employee_id, "position": "Changed",
                     "reason": "synthetic"}, "tester", db=db)
    db.flush()
    change = db.scalar(select(EmployeeChange))
    assert change.effective_date == real_date(2026, 12, 1)


def test_create_advance_default_request_date_is_the_cairo_day(db, monkeypatch):
    _freeze(monkeypatch, 2026, 11, 16, 22, 30)  # 17 Nov in Cairo, inside the 15 to 22 window
    ai.execute_plan({"action": "create_advance", "employee_id": db.employee_id, "amount": "100",
                     "reason": "synthetic"}, "tester", db=db)
    db.flush()
    assert db.scalar(select(AdvanceRequest)).request_date == real_date(2026, 11, 17)


def test_create_employee_default_hire_date_is_the_cairo_day(db, monkeypatch):
    _freeze(monkeypatch, 2026, 11, 30, 22, 30)  # 1 Dec in Cairo
    result = ai.execute_plan({"action": "create_employee", "full_name": "Synthetic New Hire", "position": "P",
                              "department_id": db.dept_id, "basic_salary": "4000", "reason": "synthetic"},
                             "tester", db=db)
    db.flush()
    assert db.get(Employee, result.params["employee_id"]).hire_date == real_date(2026, 12, 1)


def test_salary_edit_without_a_date_uses_the_cairo_month_for_the_closed_month_check(db, monkeypatch):
    # November's payroll is closed. At 30 Nov 22:30 UTC it is already December in Cairo, so a salary change with
    # no date is a current-month change and is accepted. On the server day (30 Nov) it would be refused.
    db.add(PayrollRun(period_start=real_date(2026, 11, 1), period_end=real_date(2026, 11, 30),
                      pay_date=real_date(2026, 12, 5), status="closed", created_by="synthetic"))
    db.flush()
    _freeze(monkeypatch, 2026, 11, 30, 22, 30)
    ai.execute_plan({"action": "edit_employee", "employee_id": db.employee_id, "basic_salary": "7000",
                     "reason": "synthetic"}, "tester", db=db)
    db.flush()
    assert db.get(Employee, db.employee_id).basic_salary == Decimal("7000")
    changes = db.scalars(select(EmployeeChange).where(EmployeeChange.field_name == "basic_salary")).all()
    assert [c.effective_date for c in changes] == [real_date(2026, 12, 1)]


def test_transfer_default_effective_date_is_the_cairo_day(db, monkeypatch):
    from app.models import Department
    _freeze(monkeypatch, 2026, 11, 30, 22, 30)
    other = Department(name="AI Cairo target dept", active=True)
    db.add(other)
    db.flush()
    ai.execute_plan({"action": "transfer_employee", "employee_id": db.employee_id, "department_id": other.id,
                     "reason": "synthetic"}, "tester", db=db)
    db.flush()
    change = db.scalar(select(EmployeeChange).where(EmployeeChange.field_name == "department_id"))
    assert change.effective_date == real_date(2026, 12, 1)


def test_one_national_id_rule_for_the_create_path_and_the_edit_path():
    """The create path checked every national id and the edit path checked only an Egyptian employee's, each with its
    own copy of the rule (review D16, 16 Dec 2026). One function now answers for both."""
    refusal = ai._national_id_refusal

    assert refusal("egyptian", "123"), "an Egyptian employee's id must be a valid Egyptian one"
    assert refusal(None, "123"), "an unrecorded nationality is read as Egyptian, as the edit path already did"
    assert refusal("egyptian", "29001010101134") is None
    assert refusal("foreign", "A12345678") is None, "a foreign employee's identity line is the passport"
    assert refusal("egyptian", "123", current="123") is None, "a legacy value that is not being changed is left alone"


def _create(db, **over):
    plan = {"action": "create_employee", "full_name": "Synthetic New Hire", "position": "Receptionist",
            "department_id": db.dept_id, "hire_date": "2026-01-05", "basic_salary": "6000", "daily_hours": "8",
            "reason": "synthetic create"}
    plan.update(over)
    return ai.execute_plan(plan, "tester", db=db)


def test_a_foreign_employee_created_here_keeps_the_nationality_and_the_passport(db):
    """The create path never wrote the nationality, so a foreign employee came out as NULL - read as Egyptian - and the
    certificate printed the national-id line instead of the passport (review D16, 16 Dec 2026)."""
    from app.report_builder import _id_proof, _nationality_label

    _create(db, nationality="foreign", passport_number="A12345678")
    employee = db.scalar(select(Employee).where(Employee.full_name == "Synthetic New Hire"))
    assert employee.nationality == "foreign"
    assert employee.passport_number == "A12345678" and employee.national_id is None
    assert _nationality_label(employee) == "أجنبي"
    assert _id_proof(employee) == "باسبور A12345678", "the certificate must print the passport line"


def test_a_plan_without_a_nationality_still_refuses_a_bad_national_id(db):
    with pytest.raises(ValueError):
        _create(db, national_id="123")


def test_the_create_path_and_the_edit_path_refuse_the_same_national_id(db):
    """One value, both paths: a 3-digit id is refused whether the employee is being created or edited."""
    with pytest.raises(ValueError):
        _create(db, national_id="123")
    with pytest.raises(ValueError):
        ai.execute_plan({"action": "update_employee", "employee_id": db.employee_id,
                         "fields": {"national_id": "123"}, "reason": "synthetic"}, "tester", db=db)

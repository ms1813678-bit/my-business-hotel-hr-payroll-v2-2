"""Absence day weights: set rules, roles, locks, and the payroll absence days."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import absence_weight_service as svc
from app.db import Base
from app.models import AbsenceDayWeight, AdminAccount, AuditLog, Department, Employee, EmployeeServicePeriod, LeaveRegisterEntry, PayrollRun
from app.payroll_math import absence_deduction


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        dept = Department(name="D", active=True)
        session.add(dept)
        session.flush()
        session.add(Employee(code="E1", full_name="Emp One", department_id=dept.id, position="P",
                             hire_date=date(2020, 1, 1), basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        session.flush()
        session.add(EmployeeServicePeriod(employee_id=session.scalar(select(Employee.id)), start_date=date(2020, 1, 1)))
        session.commit()
        yield session


def actor(role="assistant_manager"):
    return AdminAccount(username="u", password_hash="x", active=True, role=role)


def reg(db, d, code="U"):
    emp = db.scalar(select(Employee))
    db.add(LeaveRegisterEntry(employee_id=emp.id, work_date=date(2026, 11, d), code=code, source="test", recorded_by="t"))
    db.commit()
    return emp.id


def test_default_is_one_and_weight_two_counts_double(db):
    eid = reg(db, 3)
    reg(db, 4)
    start, end = date(2026, 11, 1), date(2026, 11, 30)
    assert svc.absence_days_for_period(db, eid, start, end) == Decimal("2")
    svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), weight=2)
    assert svc.absence_days_for_period(db, eid, start, end) == Decimal("3")
    # 6000 / 30 days * 3 = 600
    assert absence_deduction(Decimal("6000"), 2026, 11, svc.absence_days_for_period(db, eid, start, end)) == Decimal("600.00")
    assert db.scalar(select(AuditLog).where(AuditLog.action == "absence_day_weight_set")) is not None


def test_back_to_one_removes_row(db):
    eid = reg(db, 3)
    svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), weight=2)
    svc.set_weight(db, actor=actor("system_admin"), employee_id=eid, work_date=date(2026, 11, 3), weight=1)
    assert db.scalars(select(AbsenceDayWeight)).all() == []


def test_only_on_recorded_absence_day(db):
    eid = reg(db, 3, code="A")
    for d in (3, 9):
        with pytest.raises(svc.WeightRefused):
            svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, d), weight=2)


def test_roles_and_values(db):
    eid = reg(db, 3)
    # item 25: finance writes attendance like HR; only unknown roles are refused
    for role in ("viewer",):
        with pytest.raises(svc.WeightRefused):
            svc.set_weight(db, actor=actor(role), employee_id=eid, work_date=date(2026, 11, 3), weight=2)
    with pytest.raises(svc.WeightRefused):
        svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), weight=3)


def test_locked_month_refuses(db):
    eid = reg(db, 3)
    db.add(PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                      status="closed", created_by="u"))
    db.commit()
    with pytest.raises(svc.WeightRefused):
        svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), weight=2)


def test_sum_is_capped_at_days_in_month(db):
    eid = reg(db, 1)
    emp = db.scalar(select(Employee))
    for d in range(2, 31):
        reg(db, d)
    for d in range(1, 31):
        svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, d), weight=2)
    assert svc.absence_days_for_period(db, emp.id, date(2026, 11, 1), date(2026, 11, 30)) == Decimal("30")


def test_u_days_outside_service_are_not_counted(db):
    """U before hire or after exit is not counted: the prorated base already leaves those days out."""
    eid = reg(db, 3)
    reg(db, 10)
    reg(db, 25)
    period = db.scalar(select(EmployeeServicePeriod))
    period.start_date = date(2026, 11, 5)
    period.end_date = date(2026, 11, 20)
    db.commit()
    start, end = date(2026, 11, 1), date(2026, 11, 30)
    assert svc.absence_days_for_period(db, eid, start, end) == Decimal("1")       # only the 10th
    svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 3), weight=2)
    svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, 25), weight=2)
    assert svc.absence_days_for_period(db, eid, start, end) == Decimal("1")       # weight outside service adds nothing


def test_sum_is_capped_at_active_days(db):
    eid = reg(db, 5)
    for d in range(6, 9):
        reg(db, d)
    period = db.scalar(select(EmployeeServicePeriod))
    period.start_date = date(2026, 11, 5)
    period.end_date = date(2026, 11, 8)
    db.commit()
    for d in range(5, 9):
        svc.set_weight(db, actor=actor(), employee_id=eid, work_date=date(2026, 11, d), weight=2)
    assert svc.absence_days_for_period(db, eid, date(2026, 11, 1), date(2026, 11, 30)) == Decimal("4")

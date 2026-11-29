"""4c v3: an employee created on a device and not yet completed (status incomplete, salary 0, position "-") must not
show in lists, counts or assistant answers. Payroll never selects it: payroll_workflow.create_payroll_run walks
EmployeeServicePeriod rows and an incomplete employee has none until the administrator completes it."""
import pathlib
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.ai_hr_queries as q
from app.db import Base
from app.models import Department, Employee

MAIN = pathlib.Path("app/main.py").read_text(encoding="utf-8")


def _db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as db:
        d = Department(name="Reception", active=True)
        db.add(d)
        db.flush()
        for code, name, st in (("MY-0001", "Ali Active", "active"), ("MY-0002", "Ali Gone", "archived"),
                               ("MY-0003", "Ali Pending", "incomplete")):
            db.add(Employee(code=code, full_name=name, department_id=d.id, position="-", hire_date=date(2026, 1, 1),
                            basic_salary=Decimal("0"), daily_hours=Decimal("8"), status=st))
        db.commit()
    monkeypatch.setattr(q, "SessionLocal", factory)
    return factory


def test_assistant_name_and_code_lookup_skip_incomplete(monkeypatch):
    factory = _db(monkeypatch)
    with factory() as db:
        rows, _ = q._find_employees_bounded(db, "رصيد إجازة الموظف Ali")
        assert sorted(e.code for e in rows) == ["MY-0001", "MY-0002"]
        rows, _ = q._find_employees_bounded(db, "رصيد MY-0003")
        assert rows == []


def test_assistant_counts_do_not_count_incomplete(monkeypatch):
    _db(monkeypatch)
    rep = q.build_employee_count_report("كم عدد الموظفين")
    assert rep["active"] == 1 and rep["total"] == 2
    dep = q.build_employee_count_report("كم موظف غير نشط في Reception")
    assert dep["inactive"] == 1


def test_main_lists_filter_incomplete():
    assert MAIN.count('select(Employee).where(Employee.status != "incomplete")') >= 5   # alias list, import issues x2, reports
    assert MAIN.count('all_employees = db.scalars(select(Employee).where(Employee.status != "incomplete")') == 3
    for bad in ('all_employees = db.scalars(select(Employee).order_by(Employee.code)).all()',
                'employees = db.scalars(select(Employee).order_by(Employee.full_name, Employee.id)).all()',
                'employees = db.scalars(select(Employee).order_by(Employee.code)).all()'):
        assert bad not in MAIN
    assert 'select(Employee).order_by(Employee.id)).all()\n    aliases' not in MAIN


def test_payroll_selects_by_service_period_only():
    src = pathlib.Path("app/payroll_workflow.py").read_text(encoding="utf-8")
    body = src[src.index("def create_payroll_run"):]
    assert "select(EmployeeServicePeriod)" in body and "select(Employee)" not in body.split("def ", 2)[1]

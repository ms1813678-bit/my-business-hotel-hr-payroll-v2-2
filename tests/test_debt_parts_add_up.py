"""The debts page shows what a debt holds, and its parts add up to the debt (review of D11, 9 Dec 2026).

A debt of 2,500 against entries of 2,000 and 1,000 holds 1,500 of the first and all of the second. Showing the
entries' full amounts made the parts add to 3,000 on a 2,500 debt, and an entry the debt only partly holds was left
out entirely, so its money was shown as an unpaid advance instead.
"""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.payroll_workflow as pw
from app.db import Base
from app.main import debt_parts
from app.models import (AttendanceImportBatch, AttendanceMonth, Department, Employee, EmployeeDebt,
                        EmployeeServicePeriod, StaffAction)
from tests.conftest import seed_department_file

NOV = date(2026, 11, 1)


@pytest.fixture(autouse=True)
def after_month_end(monkeypatch):
    import datetime as _dt
    monkeypatch.setattr(pw, "_approval_today", lambda: _dt.date(2099, 1, 10))


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng, autoflush=False) as s:
        dep = Department(name="Reception")
        s.add(dep)
        s.flush()
        s.add(Employee(code="E1", full_name="A", department_id=dep.id, position="p", hire_date=date(2025, 1, 1),
                       status="active", basic_salary=D("500"), daily_hours=D("8"),
                       sync_uid="11111111-1111-4111-8111-111111111111"))
        s.flush()
        batches = []
        for kind in ("program_report", "fingerprint"):
            b = AttendanceImportBatch(source_type=kind, period_start=NOV, period_end=date(2026, 11, 30),
                                      original_filename=kind,
                                      file_sha256=("a" if kind == "fingerprint" else "b") * 64,
                                      uploaded_by="t", status="approved", row_count=1, issue_count=0)
            s.add(b)
            batches.append(b)
        s.flush()
        s.add(AttendanceMonth(period_start=NOV, period_end=date(2026, 11, 30),
                              program_import_batch_id=batches[0].id,
                              fingerprint_import_batch_id=batches[1].id, status="approved", created_by="hr",
                              approved_by="hr", approved_at=datetime.utcnow(), approval_reason="t"))
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 11, 20),
                                    start_reason="s"))
        s.flush()
        seed_department_file(s, NOV, "Reception")
        yield s


def test_the_parts_add_up_to_the_debt_and_never_go_negative(db):
    for amount in ("2000", "1000"):
        db.add(StaffAction(employee_id=1, kind="sanction", category="discipline", title=f"sanction {amount}",
                           is_financial=True, amount=D(amount), payroll_month=NOV, reason="r", status="approved",
                           created_by="hr", approved_by="hr", approved_at=datetime.utcnow()))
    db.flush()
    run = pw.create_payroll_run(db, year=2026, month=11, actor="hr")
    pw.approve_payroll_run(db, run, "hr")
    pw.close_payroll_run(db, run, "fin")
    db.flush()

    debt = db.scalar(select(EmployeeDebt).where(EmployeeDebt.employee_id == 1))
    parts = debt_parts(db, debt)
    assert sum(part["amount"] for part in parts) == D(debt.amount), "the parts must add up to the debt"
    assert all(part["amount"] > 0 for part in parts), "no part may be negative or empty"
    assert not any(part["label"] == "أقساط سلفة غير مسددة" for part in parts), (
        "the whole debt is explained by its entries, so nothing is left to call an unpaid advance")

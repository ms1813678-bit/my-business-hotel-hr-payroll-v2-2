"""A payroll item keeps the overtime divisor it was created with.

Mo's decision (5 Dec 2026 through Main): 8 hours for everyone, 9 for the departments HR names. The rule
payroll_workflow._employee_snapshot_on_date already states is that payroll never uses a later-effective
department for an earlier month, and the payslip prints the department on the 1st. The close used to read the
live department for the divisor, so a transfer mid-month priced the whole month by today's department while
the page said "Maintenance", and a recompute through the AI reopen path moved that money silently.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.db import Base
from app.models import (AttendanceImportBatch, AttendanceMonth, Department, Employee, EmployeeChange,
                        EmployeeServicePeriod, PayrollItem)
from app.overtime_divisor import DIVISOR, MAINTENANCE_DIVISOR, rate_divisor_for_item

START, END = date(2026, 10, 1), date(2026, 10, 31)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as s:
        s.add(Department(name="Maintenance", name_en="Maintenance", active=True))
        s.add(Department(name="Front Office", name_en="Front Office", active=True))
        s.flush()
        s.add(Employee(code="E1", full_name="Emp", department_id=1, position="P", hire_date=START,
                       status="active", basic_salary=Decimal("6000.00"), daily_hours=Decimal("8")))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=START, end_date=None, start_reason="t"))
        batches = []
        for kind in ("program_report", "fingerprint"):
            batch = AttendanceImportBatch(source_type=kind, period_start=START, period_end=END,
                                          original_filename=kind,
                                          file_sha256=("a" if kind == "fingerprint" else "b") * 64,
                                          uploaded_by="t", status="approved", row_count=1, issue_count=0)
            s.add(batch)
            batches.append(batch)
        s.flush()
        s.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
                              fingerprint_import_batch_id=batches[1].id, status="approved", created_by="t",
                              approved_by="t", approved_at=datetime.utcnow(), approval_reason="t"))
        s.commit()
        yield s


def _close(db):
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    return run, item


def _transfer_to_front_office(db):
    """HR moves the employee on the 16th: the live row holds the new department, the 1st holds Maintenance."""
    employee = db.get(Employee, 1)
    employee.department_id = 2
    db.add(EmployeeChange(employee_id=1, field_name="department_id", old_value="1", new_value="2",
                          effective_date=date(2026, 10, 16), reason="transfer"))
    db.commit()


def _price_overtime(db, item, run, hours="10"):
    item.overtime_hours = Decimal(hours)
    item.overtime_approved = True
    pw.recompute_payroll_item(item, run)
    db.flush()
    return item.overtime_amount


def test_a_transfer_mid_month_prices_the_month_by_the_department_on_the_first(db):
    _transfer_to_front_office(db)
    run, item = _close(db)
    assert item.department_name_snapshot == "Maintenance"
    assert item.overtime_divisor_hours == MAINTENANCE_DIVISOR
    assert rate_divisor_for_item(db, item) == MAINTENANCE_DIVISOR
    # 6000 / 30 / 9 x 10 = 222.22, the rate the payslip's own department implies, not 250.00 at /8.
    assert _price_overtime(db, item, run) == Decimal("222.22")


def test_a_recompute_after_the_transfer_does_not_move_the_money(db):
    run, item = _close(db)
    assert item.overtime_divisor_hours == MAINTENANCE_DIVISOR
    _transfer_to_front_office(db)
    assert rate_divisor_for_item(db, item) == MAINTENANCE_DIVISOR
    assert _price_overtime(db, item, run) == Decimal("222.22")


def test_a_month_in_an_ordinary_department_is_priced_by_eight(db):
    employee = db.get(Employee, 1)
    employee.department_id = 2
    db.commit()
    run, item = _close(db)
    assert item.department_name_snapshot == "Front Office"
    assert item.overtime_divisor_hours == DIVISOR
    assert _price_overtime(db, item, run) == Decimal("250.00")


def test_an_item_created_before_the_column_keeps_reading_the_live_department(db):
    run, item = _close(db)
    item.overtime_divisor_hours = None  # what a row written before migration 0125 holds
    db.flush()
    assert rate_divisor_for_item(db, item) == MAINTENANCE_DIVISOR
    _transfer_to_front_office(db)
    assert rate_divisor_for_item(db, item) == DIVISOR
    assert _price_overtime(db, item, run) == Decimal("250.00")

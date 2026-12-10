"""Render the payroll register and payslips in ar/en/zh for looking at. An inspection tool, not a test.

Writes PDFs to /tmp/render_fixes and PNGs beside them, using an in-memory sqlite database with synthetic rows only.
"""
import datetime as dt
import os
import subprocess
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollItemDayRate, PayrollRun
from app.payroll_math import absence_deduction_for_days, lateness_deduction_for_days
from app.payroll_register import build_payroll_register_pdf
from app.payslip import build_payslip_pdf

OUT = Path("/tmp/render_fixes")
OUT.mkdir(parents=True, exist_ok=True)


def _db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _employee(db, code, name, latin, dept, basic="8000", hours="8"):
    employee = Employee(code=code, full_name=name, full_name_latin=latin, department_id=dept.id,
                        position="فني صيانة", position_en="Maintenance Technician",
                        hire_date=dt.date(2025, 1, 1), status="active",
                        basic_salary=Decimal(basic), daily_hours=Decimal(hours))
    db.add(employee)
    db.flush()
    return employee


def build_run(wide: bool):
    db = _db()
    dept = Department(name="الصيانة", name_en="Maintenance", name_zh="维修", active=True)
    db.add(dept)
    db.flush()
    run = PayrollRun(period_start=dt.date(2026, 2, 1), period_end=dt.date(2026, 2, 28),
                     pay_date=dt.date(2026, 3, 1), status="approved", created_by="render")
    db.add(run)
    db.flush()
    people = [
        ("MY-0001", "أحمد محمد علي", "Ahmed Mohamed Ali", "8000"),
        ("MY-0002", "منى عبد الرحمن سيد", None, "6200"),
        ("MY-0003", "سارة يوسف محمود", "Sara Youssef Mahmoud", "7129"),
    ]
    items = []
    for code, name, latin, basic in people:
        employee = _employee(db, code, name, latin, dept, basic=basic)
        item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_name_snapshot=employee.full_name,
                           employee_name_latin_snapshot=employee.full_name_latin, employee_code_snapshot=employee.code,
                           department_name_snapshot=dept.name, department_name_en_snapshot=dept.name_en,
                           position_snapshot=employee.position, position_en_snapshot=employee.position_en,
                           salary_basis=Decimal(basic), base_salary=Decimal(basic), daily_hours=Decimal("8"))
        db.add(item)
        db.flush()
        items.append(item)
    first = items[0]
    # Absence on three February days and lateness on five, priced exactly the way the engine prices them.
    absent_days = [dt.date(2026, 2, 3), dt.date(2026, 2, 4), dt.date(2026, 2, 5)]
    late_days = [dt.date(2026, 2, 9), dt.date(2026, 2, 10), dt.date(2026, 2, 11), dt.date(2026, 2, 12),
                 dt.date(2026, 2, 13)]
    for day in absent_days:
        db.add(PayrollItemDayRate(payroll_item_id=first.id, work_date=day, kind="absence",
                                  rate=Decimal("8000"), quantity=Decimal("1")))
    for day in late_days:
        db.add(PayrollItemDayRate(payroll_item_id=first.id, work_date=day, kind="lateness",
                                  rate=Decimal("8000"), quantity=Decimal("15")))
    db.flush()
    first.absence_days = Decimal("3")
    first.lateness_minutes = Decimal("75")
    first.absence_deduction = absence_deduction_for_days({d: Decimal("8000") for d in absent_days}, 28)
    first.lateness_deduction = lateness_deduction_for_days(
        {(d, "late"): (Decimal("8000"), 15) for d in late_days}, Decimal("8"))
    first.attendance_bonus = Decimal("300")
    first.overtime_amount = Decimal("540")
    if wide == "medium":
        first.performance_bonus = Decimal("250")
        first.occupancy_bonus = Decimal("120")
        first.insurance_share = Decimal("420")
        first.taxes = Decimal("85")
        first.advance_deduction = Decimal("500")
        first.carried_in_deduction = Decimal("75")
    if wide is True:
        # Every column the register can carry, so the widest sheet is the one being looked at.
        first.performance_bonus = Decimal("250")
        first.occupancy_bonus = Decimal("120")
        first.other_bonus = Decimal("90")
        first.staff_reward_amount = Decimal("150")
        first.insurance_share = Decimal("420")
        first.taxes = Decimal("85")
        first.advance_deduction = Decimal("500")
        first.staff_sanction_amount = Decimal("60")
        first.carried_in_deduction = Decimal("75")
        first.other_deductions = Decimal("40")
        first.carried_out_amount = Decimal("130")
        first.leave_cash_amount = Decimal("900")
    from app.payroll_workflow import recompute_payroll_item
    for item in items:
        recompute_payroll_item(item, run)
    db.commit()
    return db, run, items


def render(kind: str, wide):
    db, run, items = build_run(wide)
    for language in ("ar", "en", "zh"):
        if kind == "register":
            payload = build_payroll_register_pdf(db, run, dt.datetime(2026, 12, 10, 12, 0), language=language)
            tag = {True: "wide", False: "narrow", "medium": "medium"}[wide]
            name = f"register-{tag}-{language}"
        else:
            payload = build_payslip_pdf(run, items[0], (Decimal("0"), Decimal("0"), "unpaid"),
                                        dt.datetime(2026, 12, 10, 12, 0), language=language)
            name = f"payslip-{language}"
        path = OUT / f"{name}.pdf"
        path.write_bytes(payload)
        subprocess.run(["pdftoppm", "-png", "-r", "110", str(path), str(OUT / name)], check=True)
        pages = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout
        page_line = [line for line in pages.splitlines() if line.startswith("Pages")] or ["?"]
        print(f"{name}: {page_line[0].strip()}")


if __name__ == "__main__":
    render("register", wide=False)
    render("register", wide="medium")
    render("register", wide=True)
    render("payslip", wide=False)
    print(sorted(os.listdir(OUT)))

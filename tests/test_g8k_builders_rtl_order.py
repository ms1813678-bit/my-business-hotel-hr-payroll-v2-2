"""Patch K v3: every PDF builder that draws cell paragraphs reads a wrapped
Arabic name in reading order, checked on the rendered PDF with pdftotext.

Synthetic data only (G8K prefix), SQLite in memory. The name is distinct words
so the page text can be compared word by word.
"""
import shutil
import subprocess
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.report_builder as rb
from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.report_builder import ReportSelection

pytestmark = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="pdftotext is needed to read the rendered PDF back"
)

NAME_6 = "زكريا منصور فتحي شلبي عوض بسيوني"
NAME_LONG = "زكريا منصور فتحي شلبي عوض بسيوني خميس درويش سعفان حجازي نصار قطب عاشور"  # forces a wrap on the wide payslip cell


def _factory(name):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="G8K قسم", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(
            code="G8K-0001", full_name=name, department_id=dept.id, position="موظف",
            hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(emp)
        db.flush()
        run = PayrollRun(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            pay_date=date(2026, 12, 5), status="approved", created_by="g8k",
        )
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=emp.id, employee_name_snapshot=emp.full_name,
            employee_code_snapshot=emp.code, department_name_snapshot=dept.name, position_snapshot="موظف",
            salary_basis=Decimal("6000"), base_salary=Decimal("6000"), daily_hours=Decimal("8"), net_pay=Decimal("6000"),
        ))
    return engine, factory


def _name_words_in_pdf(pdf_bytes, name, tmp_path):
    path = tmp_path / "out.pdf"
    path.write_bytes(pdf_bytes)
    text = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    text = unicodedata.normalize("NFKC", text).replace("\u202b", "").replace("\u202c", "")
    wanted = set(name.split())
    return [word for word in text.split() if word in wanted]


def _run(name, build, tmp_path):
    engine, factory = _factory(name)
    try:
        with factory() as db:
            return _name_words_in_pdf(build(db), name, tmp_path)
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_monthly_pdf_name_reads_in_reading_order(tmp_path):
    got = _run(NAME_6, lambda db: rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language="ar"), tmp_path)
    assert got == NAME_6.split()


def test_custom_pdf_name_reads_in_reading_order(tmp_path):
    def build(db):
        selection = ReportSelection()
        selection.report_type = "payroll"
        selection.period_choice = "custom"
        selection.start_date = date(2026, 11, 1)
        selection.end_date = date(2026, 11, 30)
        selection.fields = [
            "emp_name", "emp_code", "emp_department", "emp_nationality", "emp_id_proof", "emp_hire_date",
            "pay_basic", "pay_allowances", "pay_deductions", "pay_advances", "pay_net", "pay_work_days",
            "att_present", "att_absent", "att_late", "att_overtime",
        ]
        return rb.build_custom_pdf(db, selection, language="ar")

    assert _run(NAME_6, build, tmp_path) == NAME_6.split()


def test_payslip_pdf_name_reads_in_reading_order(tmp_path):
    from app.payslip import build_payslip_pdf

    def build(db):
        run = db.scalar(select(PayrollRun))
        item = db.scalar(select(PayrollItem))
        return build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc), language="ar")

    assert _run(NAME_LONG, build, tmp_path) == NAME_LONG.split()

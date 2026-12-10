"""A register column is as wide as its header, not only as its figures.

Main, 10 Dec 2026: the column width was measured on the amounts alone, so on a sheet with eleven columns and up the
English page cut "Basic after proration" and the Chinese page split a word in half. These tests print a register that
carries every column the page can hold and read it back with pdftotext: a word that was split does not appear in the
text layer at all, so a whole word in the extracted text is the evidence the page kept it whole. Synthetic rows only.
"""
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.payroll_register import build_payroll_register_pdf
from app.payroll_workflow import recompute_payroll_item

pytestmark = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="pdftotext is needed to read the printed register back"
)


def _wide_register():
    """A run whose one employee carries every earning and deduction line, so every column is on the page."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    department = Department(name="الصيانة", name_en="Maintenance", active=True)
    db.add(department)
    db.flush()
    run = PayrollRun(period_start=date(2026, 2, 1), period_end=date(2026, 2, 28), pay_date=date(2026, 3, 1),
                     status="approved", created_by="test")
    db.add(run)
    db.flush()
    for code, name, basic in (("MY-0001", "أحمد محمد علي", "8000"), ("MY-0002", "منى عبد الرحمن سيد", "6200")):
        employee = Employee(code=code, full_name=name, department_id=department.id, position="فني صيانة",
                            position_en="Maintenance Technician", hire_date=date(2025, 1, 1), status="active",
                            basic_salary=Decimal(basic), daily_hours=Decimal("8"))
        db.add(employee)
        db.flush()
        item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
                           employee_name_snapshot=employee.full_name, department_name_snapshot=department.name,
                           department_name_en_snapshot=department.name_en, position_snapshot=employee.position,
                           position_en_snapshot=employee.position_en, salary_basis=Decimal(basic),
                           base_salary=Decimal(basic), daily_hours=Decimal("8"),
                           attendance_bonus=Decimal("300"), performance_bonus=Decimal("250"),
                           occupancy_bonus=Decimal("120"), other_bonus=Decimal("90"),
                           staff_reward_amount=Decimal("150"), overtime_amount=Decimal("540"),
                           insurance_share=Decimal("420"), taxes=Decimal("85"), advance_deduction=Decimal("500"),
                           staff_sanction_amount=Decimal("60"), carried_in_deduction=Decimal("75"),
                           other_deductions=Decimal("40"), carried_out_amount=Decimal("130"),
                           leave_cash_amount=Decimal("900"))
        db.add(item)
        db.flush()
        recompute_payroll_item(item, run)
    db.commit()
    return db, run


def _printed(db, run, language: str) -> str:
    pdf = build_payroll_register_pdf(db, run, datetime(2026, 12, 10, 12, 0), language=language)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdftotext", str(path), "-"], capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    # The Arabic page prints presentation forms of the letters; NFKC maps them back to what a comparison expects.
    text = unicodedata.normalize("NFKC", out)
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


@pytest.mark.parametrize("language, headers", [
    ("en", ["proration", "Attendance", "Performance", "Contribution", "Earnings", "Deductions", "previous"]),
    ("zh", ["按比例折算后基本工资", "扣款总额", "应付净额", "全勤奖", "绩效奖金", "保险缴款", "预支扣款"]),
    ("ar", ["الخصومات", "المستحقات", "التناسب", "مكافأة", "حضور", "الضرائب"]),
])
def test_every_header_word_is_printed_whole(language, headers):
    db, run = _wide_register()
    text = _printed(db, run, language)
    # pdftotext separates CJK glyphs with spaces on some builds; compare the Chinese without whitespace.
    flat = text.replace(" ", "").replace("\n", "") if language == "zh" else text
    for word in headers:
        assert word in flat, (language, word)


def test_the_figures_and_their_totals_are_printed_whole():
    from sqlalchemy import select

    db, run = _wide_register()
    items = list(db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id)))
    text = _printed(db, run, "en")
    net_total = sum(Decimal(item.net_pay) for item in items)
    # A column too narrow for its figure breaks it, which is how a total printed as "20,10 / 0".
    for figure in [f"{Decimal(item.net_pay):,.0f}" for item in items] + [f"{net_total:,.0f}"]:
        assert figure in text, figure

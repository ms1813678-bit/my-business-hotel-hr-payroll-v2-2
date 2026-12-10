"""A bilingual payslip line is one line of print: its Arabic half and its Chinese half never separate across a page.

The Arabic payslip prints the Chinese line under every label, because that is Mo's own decision on the approved
preview (memory: knowledge/decisions/my-business-hotel-payroll-documents-and-allowances.md, «إعادة تصميم القسيمة»,
4 Dec 2026 22:36 and 22:38). The defect is the page break: on a long sheet the Chinese half of the amount in words
landed alone at the top of page 2, away from the Arabic it belongs to, and the signature block could split the same
way (reviewer on 36ce4781, through Instinct, 10 Dec 2026).

These tests read the printed PDF back page by page with pdftotext and assert that no page carries one half of a pair
without the other. They fail if the keep-with-next styles or the signature block's KeepTogether go away.
"""
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollItemDayRate, PayrollRun
from app.payroll_math import lateness_deduction_for_days
from app.payslip import build_payslip_pdf

pytestmark = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="pdftotext is needed to read the printed payslip back"
)

BASIC = Decimal("8000")
DAILY_HOURS = Decimal("8")
PERIOD_START = date(2026, 3, 1)
LATE_DAYS = 30
ARABIC_WORDS = "فقط"
CHINESE_WORDS = "埃及镑"
SIGNATURE = "签收签名"
DATE_LABEL = "日期"


def _run_item(late_days: int = LATE_DAYS, note: str = ""):
    """A March payslip with a lateness line on every one of ``late_days`` days, long enough to run to two pages."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    department = Department(name="الاستقبال", name_en="Reception", active=True)
    db.add(department)
    db.flush()
    employee = Employee(code="MY-0002", full_name="منى عبد الرحمن", full_name_latin="Mona Abdelrahman",
                        department_id=department.id, position="موظف استقبال", position_en="Receptionist",
                        hire_date=date(2025, 1, 1), status="active", basic_salary=BASIC, daily_hours=DAILY_HOURS)
    db.add(employee)
    db.flush()
    run = PayrollRun(period_start=PERIOD_START, period_end=date(2026, 3, 31), pay_date=date(2026, 4, 1),
                     status="approved", created_by="test")
    db.add(run)
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
                       employee_name_snapshot=employee.full_name,
                       employee_name_latin_snapshot=employee.full_name_latin,
                       department_name_snapshot=department.name, department_name_en_snapshot=department.name_en,
                       position_snapshot=employee.position, position_en_snapshot=employee.position_en,
                       salary_basis=BASIC, base_salary=BASIC, daily_hours=DAILY_HOURS,
                       absence_days=Decimal("0"))
    db.add(item)
    db.flush()
    days = [PERIOD_START + timedelta(days=offset) for offset in range(late_days)]
    for day in days:
        db.add(PayrollItemDayRate(payroll_item_id=item.id, work_date=day, kind="lateness",
                                  rate=BASIC, quantity=Decimal("15")))
    db.flush()
    item.lateness_deduction = lateness_deduction_for_days(
        {(day, "late"): (BASIC, 15) for day in days}, DAILY_HOURS)
    item.note = note
    item.net_pay = (BASIC - item.lateness_deduction).quantize(Decimal("1"))
    db.commit()
    # The session stays open: the per-day note reads the stored day rows through it, as on the real sheet.
    return db, run, item


def _pages(run, item, language: str = "ar") -> list:
    pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                            datetime.now(timezone.utc), language=language)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        text = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True,
                              encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    # pdftotext returns the Arabic glyphs in their presentation forms; NFKC maps them back to letters so a
    # search for «فقط» finds the printed line instead of passing because the letterforms differ.
    return [unicodedata.normalize("NFKC", page) for page in text.split("\f") if page.strip()]


def test_the_sheet_is_long_enough_for_a_page_break_to_matter():
    """Guards the fixture: on one page the assertions below would pass without entering the keep rules at all."""
    db, run, item = _run_item()
    try:
        assert len(_pages(run, item)) >= 2
    finally:
        db.close()


def test_the_amount_in_words_keeps_its_arabic_and_chinese_halves_on_one_page():
    db, run, item = _run_item()
    try:
        pages = _pages(run, item)
        carriers = [(index, page) for index, page in enumerate(pages, start=1) if ARABIC_WORDS in page or CHINESE_WORDS in page]
        assert carriers, "the amount in words is missing from the sheet"
        for index, page in carriers:
            assert ARABIC_WORDS in page, f"page {index} carries the Chinese half of the amount in words without the Arabic"
            assert CHINESE_WORDS in page, f"page {index} carries the Arabic half of the amount in words without the Chinese"
    finally:
        db.close()


def test_the_signature_block_stays_on_one_page():
    # Twenty lateness days is the sheet length at which the block lands on the page edge: measured against the
    # old behaviour, the signature line printed at the bottom of page 1 and the date line at the top of page 2.
    db, run, item = _run_item(late_days=20)
    try:
        pages = _pages(run, item)
        holders = [(index, page) for index, page in enumerate(pages, start=1) if SIGNATURE in page or DATE_LABEL in page]
        assert holders, "the signature block is missing from the sheet"
        for index, page in holders:
            assert SIGNATURE in page, f"page {index} carries the date line without the signature line"
            assert DATE_LABEL in page, f"page {index} carries the signature line without the date line"
    finally:
        db.close()

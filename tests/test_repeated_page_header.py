"""Every page of a printed document names itself.

The hotel, the document and the period were drawn in the body of page one only, so a second sheet arrived with no idea
what it was: the register, the payslip when its sections run long, the employee card, the monthly report and the custom
reports all share one canvas (`_NumberedCanvas` in app/report_builder.py), and that canvas drew a footer only
(reviewer's user journey on the paid head, 10 Dec 2026, through Main). The fix is in the canvas, once, and these tests
read the printed pages back.
"""

import subprocess
import tempfile
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.report_builder as rb
from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun

EMPLOYEES = 60
HOTEL = "M.Y. Business Hotel"


def _factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="Front Office", active=True)
        db.add(dept)
        db.flush()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                         status="approved", created_by="header-test")
        db.add(run)
        db.flush()
        for index in range(1, EMPLOYEES + 1):
            emp = Employee(
                code=f"HD-{index:04d}", full_name=f"Employee {index:02d}", department_id=dept.id, position="Receptionist",
                hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
            )
            db.add(emp)
            db.flush()
            db.add(PayrollItem(
                payroll_run_id=run.id, employee_id=emp.id, employee_name_snapshot=emp.full_name,
                employee_code_snapshot=emp.code, department_name_snapshot=dept.name, position_snapshot="Receptionist",
                salary_basis=Decimal("6000"), base_salary=Decimal("6000"), daily_hours=Decimal("8"),
                net_pay=Decimal("6000"),
            ))
    return engine, factory


def _page_text(pdf: bytes, page: int) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", "-f", str(page), "-l", str(page), str(path), "-"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout
    finally:
        path.unlink(missing_ok=True)
    return unicodedata.normalize("NFKC", out)


def _page_count(pdf: bytes) -> int:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    for line in out.splitlines():
        if line.startswith("Pages:"):
            return int(line.split()[1])
    raise AssertionError(out)


@pytest.fixture()
def monthly_pdf():
    engine, factory = _factory()
    try:
        with factory() as db:
            pdf = rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language="ar")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    assert pdf.startswith(b"%PDF")
    return pdf


def test_the_monthly_report_reaches_a_second_page(monthly_pdf):
    """The rest of the file is about pages after the first, so the document has to have one."""
    assert _page_count(monthly_pdf) >= 2


def test_every_page_after_the_first_names_the_hotel_and_the_document(monthly_pdf):
    pages = _page_count(monthly_pdf)
    for page in range(2, pages + 1):
        text = _page_text(monthly_pdf, page)
        assert HOTEL in text, f"page {page} of the monthly report does not name the hotel:\n{text[:400]}"
        assert "التقرير الشهري" in text, f"page {page} does not name the document:\n{text[:400]}"
        assert "11/2026" in text, f"page {page} does not carry the month:\n{text[:400]}"


def test_the_first_page_is_unchanged_by_the_header(monthly_pdf, monkeypatch):
    """Page one carries the name and the period in its body; drawing the header there would print them twice.

    Proved by building the same report with the header switched off and comparing page one line for line.
    """
    without = _without_header(monkeypatch, lambda db: rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language="ar"))
    assert _page_text(monthly_pdf, 1) == _page_text(without, 1)


def test_a_one_page_payslip_gains_no_header(monkeypatch):
    """The payslip is one page: its only sheet must come out exactly as it did before the header existed."""
    from app.payslip import build_payslip_pdf

    def build(db):
        run = db.scalar(select(PayrollRun))
        item = db.scalar(select(PayrollItem))
        return build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                                 datetime.now(timezone.utc), language="ar")

    with_header = _build(build)
    assert _page_count(with_header) == 1
    without = _without_header(monkeypatch, build)
    assert _page_text(with_header, 1) == _page_text(without, 1)


def _build(builder):
    engine, factory = _factory()
    try:
        with factory() as db:
            return builder(db)
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def _without_header(monkeypatch, builder):
    original = rb._NumberedCanvas.build

    def build_without_header(*args, **kwargs):
        kwargs["header_text"] = None
        return original(*args, **kwargs)

    monkeypatch.setattr(rb._NumberedCanvas, "build", staticmethod(build_without_header))
    try:
        return _build(builder)
    finally:
        monkeypatch.setattr(rb._NumberedCanvas, "build", staticmethod(original))


@pytest.fixture()
def monthly_pdf_zh():
    engine, factory = _factory()
    try:
        with factory() as db:
            pdf = rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language="zh")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    assert pdf.startswith(b"%PDF")
    return pdf


def test_every_page_of_the_chinese_report_names_the_hotel_and_the_month(monthly_pdf_zh):
    """The header drew with _pdf_cell while the footer drew with the page's own renderer, so on the Chinese sheet the
    header line came out as its title only: no hotel, no month (reviewer on 36ce4781, through Instinct, 10 Dec 2026)."""
    pages = _page_count(monthly_pdf_zh)
    assert pages >= 2
    for page in range(2, pages + 1):
        text = _page_text(monthly_pdf_zh, page)
        assert HOTEL in text, f"page {page} of the Chinese report does not name the hotel: {text[:400]}"
        assert "月度报表" in text, f"page {page} does not name the document: {text[:400]}"
        assert "11/2026" in text, f"page {page} does not carry the month: {text[:400]}"

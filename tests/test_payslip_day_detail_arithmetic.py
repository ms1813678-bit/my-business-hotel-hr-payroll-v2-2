"""The per-day deduction note on the payslip has to be checkable from the sheet itself.

Main, 10 Dec 2026: the note printed the monthly basic beside a weight and no divisor, so a line read
"03/02/2026 8,000 x 1" next to a deduction of 857. Anyone holding the paper multiplies that to 24,000 and cannot
believe the figure beside it. Every line now carries the divisor the figure was priced with, and the note's own result
equals the deduction printed in the panel. These tests read the real PDF back with pdftotext and redo the arithmetic.
"""
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollItemDayRate, PayrollRun
from app.payroll_math import absence_deduction_for_days, lateness_deduction_for_days
from app.payslip import build_payslip_pdf
from app.print_amounts import printed_pounds

pytestmark = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="pdftotext is needed to read the printed payslip back"
)

ABSENT_DAYS = [date(2026, 2, 3), date(2026, 2, 4), date(2026, 2, 5)]
LATE_DAYS = [date(2026, 2, 9), date(2026, 2, 10), date(2026, 2, 11), date(2026, 2, 12), date(2026, 2, 13)]
BASIC = Decimal("8000")
DAILY_HOURS = Decimal("8")


def _run_item(manual_absence: bool = False):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    department = Department(name="الصيانة", name_en="Maintenance", active=True)
    db.add(department)
    db.flush()
    employee = Employee(code="MY-0001", full_name="أحمد محمد علي", full_name_latin="Ahmed Mohamed Ali",
                        department_id=department.id, position="فني صيانة", position_en="Maintenance Technician",
                        hire_date=date(2025, 1, 1), status="active", basic_salary=BASIC, daily_hours=DAILY_HOURS)
    db.add(employee)
    db.flush()
    run = PayrollRun(period_start=date(2026, 2, 1), period_end=date(2026, 2, 28), pay_date=date(2026, 3, 1),
                     status="approved", created_by="test")
    db.add(run)
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
                       employee_name_snapshot=employee.full_name,
                       employee_name_latin_snapshot=employee.full_name_latin,
                       department_name_snapshot=department.name, department_name_en_snapshot=department.name_en,
                       position_snapshot=employee.position, position_en_snapshot=employee.position_en,
                       salary_basis=BASIC, base_salary=BASIC, daily_hours=DAILY_HOURS,
                       absence_days=Decimal(len(ABSENT_DAYS)))
    db.add(item)
    db.flush()
    for day in ABSENT_DAYS:
        db.add(PayrollItemDayRate(payroll_item_id=item.id, work_date=day, kind="absence",
                                  rate=BASIC, quantity=Decimal("1")))
    for day in LATE_DAYS:
        db.add(PayrollItemDayRate(payroll_item_id=item.id, work_date=day, kind="lateness",
                                  rate=BASIC, quantity=Decimal("15")))
    db.flush()
    item.absence_days_manual = manual_absence
    item.absence_deduction = absence_deduction_for_days({day: BASIC for day in ABSENT_DAYS}, 28)
    item.lateness_deduction = lateness_deduction_for_days(
        {(day, "late"): (BASIC, 15) for day in LATE_DAYS}, DAILY_HOURS)
    item.net_pay = (BASIC - item.absence_deduction - item.lateness_deduction).quantize(Decimal("1"))
    db.commit()
    # The session stays open: the note reads the stored day rows through it, as it does on the real sheet.
    return db, run, item


def _printed(run, item, language: str) -> str:
    pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                            datetime.now(timezone.utc), language=language)
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    # The Arabic line carries the bidi controls that keep its arithmetic in one left-to-right run; they are marks, not
    # text, so they come out before the arithmetic is read back.
    return "".join(ch for ch in unicodedata.normalize("NFKC", out) if unicodedata.category(ch) != "Cf")


def _terms(text: str) -> list:
    """The note's arithmetic as printed: every day term with its divisor, and the result at the end."""
    import re

    found = re.findall(r"(\d{2}/\d{2}/\d{4}) ([\d,]+) ÷ (\d+) × ([\d.]+)", text)
    # The closing bracket of a wrapped term can land at the start of its line in the Arabic text layer, so it is
    # optional here; the page itself prints it in place (checked on the rendered page).
    late = re.findall(r"(\d{2}/\d{2}/\d{4}) ([\d,]+) × (\d+) ÷ \((\d+) × 30 × 60\)?", text)
    results = [int(value) for value in re.findall(r"= ([\d,]+)", text.replace(",", ""))]
    return found, late, results


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_every_printed_day_carries_the_divisor_and_the_note_adds_up(language):
    _db, run, item = _run_item()
    text = _printed(run, item, language)
    absent, late, results = _terms(text)

    # Every absent day prints the month's own days as its divisor, and every late day the minutes base. The order is
    # the order printed on the English and Chinese sheets; the Arabic sheet's text layer reorders a wrapped line, so
    # the same days are compared as a set there.
    expected_absent = [(day.strftime("%d/%m/%Y"), "8,000", "28", "1") for day in ABSENT_DAYS]
    expected_late = [(day.strftime("%d/%m/%Y"), "8,000", "15", "8") for day in LATE_DAYS]
    if language == "ar":
        assert sorted(absent) == sorted(expected_absent)
        assert sorted(late) == sorted(expected_late)
    else:
        assert absent == expected_absent
        assert late == expected_late

    # Redoing the printed arithmetic reaches the printed result, and the result is the figure in the panel.
    absence = sum(Decimal(rate.replace(",", "")) / Decimal(divisor) * Decimal(weight)
                  for _day, rate, divisor, weight in absent)
    lateness = sum(Decimal(rate.replace(",", "")) * Decimal(minutes) / (Decimal(hours) * 30 * 60)
                   for _day, rate, minutes, hours in late)
    # A sheet prints whole pounds, so the figure the reader reaches and the figure in the panel are both rounded once.
    assert printed_pounds(absence) == printed_pounds(item.absence_deduction)
    assert printed_pounds(lateness) == printed_pounds(item.lateness_deduction)
    assert int(printed_pounds(item.absence_deduction)) in results
    assert int(printed_pounds(item.lateness_deduction)) in results


def test_a_figure_hr_typed_prints_no_basis_it_did_not_use():
    _db, run, item = _run_item(manual_absence=True)
    text = _printed(run, item, "en")
    absent, late, _results = _terms(text)
    # Absence days typed as a number are not priced from the stored days, so the note claims no basis for them.
    assert absent == []
    assert late

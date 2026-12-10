"""End to end: a payroll run takes absence days from the U register, weight 2 counts double, service days bound it."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import payroll_workflow as pw
from app.db import Base
from app.models import (AbsenceDayWeight, AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth,
                        Department, Employee, EmployeeServicePeriod, LeaveRegisterEntry, PayrollItem)

START, END = date(2026, 10, 1), date(2026, 10, 31)


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as s:
        s.add(Department(name="D", active=True))
        s.flush()
        s.add(Employee(code="E1", full_name="Emp", department_id=1, position="P", hire_date=date(2026, 10, 10),
                       status="active", basic_salary=Decimal("6200.00"), daily_hours=Decimal("8")))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2026, 10, 10), end_date=None, start_reason="t"))
        batches = []
        for kind in ("program_report", "fingerprint"):
            b = AttendanceImportBatch(source_type=kind, period_start=START, period_end=END, original_filename=kind,
                                      file_sha256=("a" if kind == "fingerprint" else "b") * 64, uploaded_by="t",
                                      status="approved", row_count=1, issue_count=0)
            s.add(b)
            batches.append(b)
        s.flush()
        s.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
                              fingerprint_import_batch_id=batches[1].id, status="approved", created_by="t",
                              approved_by="t", approved_at=datetime.utcnow(), approval_reason="t"))
        s.commit()
        yield s


def _u(db, *days):
    for d in days:
        db.add(LeaveRegisterEntry(employee_id=1, work_date=date(2026, 10, d), code="U", source="t", recorded_by="t"))
    db.commit()


def test_run_deducts_u_days_with_weight_and_ignores_days_before_hire(db):
    _u(db, 3, 12, 13)                      # the 3rd is before hire (10th): not counted
    db.add(AbsenceDayWeight(employee_id=1, work_date=date(2026, 10, 13), weight=2, set_by="hr"))
    db.commit()
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    assert item.absence_days == Decimal("3")                       # 12th = 1, 13th = 2
    # base = 6200 x 22 active days / 31 = 4400; deduction = 6200 / 31 x 3 = 600
    assert item.absence_deduction == Decimal("600.00")


def test_run_without_u_days_has_no_absence(db):
    run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
    item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
    assert item.absence_days == Decimal("0") and item.absence_deduction == Decimal("0.00")


# ---------------------------------------------------------------------------------------------------------------------
# One employee, a 31-day month, a raise effective the 16th, three absence days and five late days.
# The run is built start to finish, the figure has to be right, the recompute has to give the same figure, and the
# printed payslip has to show the per-day basis behind the deduction.
# ---------------------------------------------------------------------------------------------------------------------

RAISE_DAY = date(2026, 10, 16)
LATE_DAYS = {6: 5, 7: 10, 19: 12, 22: 20, 23: 7}   # 5 and 7 minutes sit in the tolerated band and cost nothing
ABSENCE_DAYS = (5, 20, 21)


def _raised_session():
    """The same month, but hired on the 1st and with a basic salary raised from 6,200 to 8,000 on the 16th."""
    from app.models import EmployeeChange

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    department = Department(name="D", active=True)
    db.add(department)
    db.flush()
    # The live salary is the one the raise set: the change history has to agree with it, or payroll refuses the
    # history as inconsistent. The snapshot on the 1st is then 6,200 from the change itself.
    db.add(Employee(code="E1", full_name="Emp", department_id=department.id, position="P",
                    hire_date=START, status="active", basic_salary=Decimal("8000.00"), daily_hours=Decimal("8")))
    db.flush()
    db.add(EmployeeServicePeriod(employee_id=1, start_date=START, end_date=None, start_reason="t"))
    db.add(EmployeeChange(employee_id=1, field_name="basic_salary", old_value="6200", new_value="8000",
                          effective_date=RAISE_DAY, reason="raise"))
    batches = []
    for kind in ("program_report", "fingerprint"):
        batch = AttendanceImportBatch(source_type=kind, period_start=START, period_end=END, original_filename=kind,
                                      file_sha256=("a" if kind == "fingerprint" else "b") * 64, uploaded_by="t",
                                      status="approved", row_count=1, issue_count=0)
        db.add(batch)
        batches.append(batch)
    db.flush()
    db.add(AttendanceMonth(period_start=START, period_end=END, program_import_batch_id=batches[0].id,
                           fingerprint_import_batch_id=batches[1].id, status="approved", created_by="t",
                           approved_by="t", approved_at=datetime.utcnow(), approval_reason="t"))
    for day, minutes in LATE_DAYS.items():
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=1, work_date=date(2026, 10, day), status="approved",
            scheduled_start_at=datetime(2026, 10, day, 8, 0), scheduled_end_at=datetime(2026, 10, day, 16, 0),
            first_clock_in=datetime(2026, 10, day, 8, 0) + timedelta(minutes=minutes),
            last_clock_out=datetime(2026, 10, day, 16, 0),
        ))
    db.commit()
    return db


def test_a_month_with_a_raise_three_absences_and_five_late_days_end_to_end():
    """The whole month, start to finish, and the printed basis behind the deduction."""
    import shutil
    import subprocess
    import tempfile
    import unicodedata
    from pathlib import Path as _Path

    from app.models import PayrollItemDayRate
    from app.payslip import build_payslip_pdf

    db = _raised_session()
    try:
        _u(db, *ABSENCE_DAYS)
        run = pw.create_payroll_run(db, year=2026, month=10, actor="hr")
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))

        # Absence: each day at the basic salary in force on it, over the month's 31 days.
        # (6,200 + 8,000 + 8,000) / 31 = 716.129... -> 716.13. One rate for the month would give 600.00 or 774.19.
        assert item.absence_days == Decimal("3")
        assert item.absence_deduction == Decimal("716.13"), item.absence_deduction
        # Lateness: the charged minutes on the 7th at 6,200 and on the 19th, 22nd at 8,000, divided once.
        # (6,200 x 10 + 8,000 x 12 + 8,000 x 20) / (8 x 30 x 60) = 318,000 / 14,400 = 22.083... -> 22.08
        assert item.late_minutes == 5 + 10 + 12 + 20 + 7
        assert item.lateness_deduction == Decimal("22.08"), item.lateness_deduction

        rows = db.scalars(select(PayrollItemDayRate).where(PayrollItemDayRate.payroll_item_id == item.id)).all()
        absence_rows = sorted((r.work_date, r.rate, r.quantity) for r in rows if r.kind == "absence")
        assert [(d.day, Decimal(rate), Decimal(q)) for d, rate, q in absence_rows] == [
            (5, Decimal("6200"), Decimal("1")), (20, Decimal("8000"), Decimal("1")),
            (21, Decimal("8000"), Decimal("1"))]
        late_rows = sorted((r.work_date, r.rate, r.quantity) for r in rows if r.kind == "lateness")
        assert [(d.day, Decimal(rate), Decimal(q)) for d, rate, q in late_rows] == [
            (7, Decimal("6200"), Decimal("10")), (19, Decimal("8000"), Decimal("12")),
            (22, Decimal("8000"), Decimal("20"))]

        pw.approve_payroll_run(db, run, "hr", today=date(2026, 11, 1))
        db.refresh(item)
        approved = (item.absence_deduction, item.lateness_deduction, item.net_pay)

        # The same recompute, and a recompute after the salary is edited again: the printed figures do not move.
        pw.recompute_payroll_item(item, run)
        assert (item.absence_deduction, item.lateness_deduction, item.net_pay) == approved
        from app.models import EmployeeChange
        db.add(EmployeeChange(employee_id=1, field_name="basic_salary", old_value="8000", new_value="9000",
                              effective_date=date(2026, 10, 25), reason="later edit"))
        db.commit()
        pw.recompute_payroll_item(item, run)
        assert (item.absence_deduction, item.lateness_deduction, item.net_pay) == approved

        if shutil.which("pdftotext") is None:
            pytest.skip("pdftotext is needed to read the printed payslip back")

        def printed(language):
            pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                                    datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc), language=language)
            assert pdf.startswith(b"%PDF")
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
                handle.write(pdf)
                path = _Path(handle.name)
            try:
                out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True,
                                     encoding="utf-8", check=True).stdout
            finally:
                path.unlink(missing_ok=True)
            # pdftotext returns shaped Arabic presentation forms; NFKC maps them back to the letters we compare.
            return unicodedata.normalize("NFKC", out)

        # The payslip is one page, and the deduction carries the basis it was priced from: day, rate, weight.
        english = printed("en")
        assert english.count("\f") == 1, "the payslip must stay on one page"
        assert ("Daily deduction detail" in english)
        # The line now carries the divisor the engine priced the month with, so the arithmetic on the sheet can be
        # checked by hand: 6,200 ÷ 31 × 1 = 200. Each day's rate, divisor and weight are asserted separately because
        # the note wraps across lines and a wrapping change is not a figure change (10 Dec 2026; the numbers are the
        # ones the engine produced and are not touched).
        for token in ("05/10/2026 6,200 ÷ 31 × 1", "20/10/2026 8,000 ÷ 31 × 1", "21/10/2026 8,000 ÷ 31 × 1",
                      "07/10/2026 6,200 × 10 ÷ (8 × 30 × 60)", "19/10/2026 8,000 × 12 ÷ (8 × 30 × 60)",
                      "22/10/2026 8,000 × 20 ÷ (8 × 30 × 60)"):
            assert token in english, (token, english)
        assert "Absence Deduction:" in english and "= 716" in english, english
        assert "Late/Early Departure Deduction:" in english and "= 22" in english, english
        arabic = printed("ar")
        assert arabic.count("\f") == 1, "the payslip must stay on one page"
        assert "تفصيل الخصم اليومي" in arabic
        for day in ("05/10/2026", "20/10/2026", "21/10/2026", "07/10/2026", "19/10/2026", "22/10/2026"):
            assert day in arabic, day
    finally:
        db.close()

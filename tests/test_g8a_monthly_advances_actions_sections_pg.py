"""Item 8أ (real PostgreSQL, synthetic data only): the ready monthly PDF's
advances (option 5) and staff-actions (option 6) sections keep the same
period bases as the custom report engine they wrap - advances by request
date, staff actions by entry month - verified in the rendered PDF's own text
(decoded through the PDF ToUnicode tables, no screenshot needed).
"""
import re
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete

from app.db import SessionLocal, engine
from app.models import (
    CAIRO_TZ,
    AdvanceRequest,
    Department,
    Employee,
    StaffAction,
)
from app.report_builder import build_monthly_pdf
from tests.pdf_text_probe import text_by_font

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql" or engine.url.host not in {"127.0.0.1", "localhost"},
    reason="8أ monthly section pins run on the real loopback PostgreSQL only",
)

CREATOR = "g8m-synthetic"
MONTH = date(2026, 11, 1)


def _pdf_text(pdf: bytes) -> str:
    # The probe decodes text runs cell by cell; spaces at run boundaries can
    # drop, so compare with spaces removed.
    return "".join(text_by_font(pdf).values()).replace(" ", "")


@pytest.fixture()
def synthetic():
    with SessionLocal() as db:
        dept = Department(name="G8M Dept", active=True)
        db.add(dept)
        db.flush()
        employee = Employee(
            code="G8M-0001", full_name="G8M Synthetic Employee", department_id=dept.id,
            position="synthetic", hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.commit()
        ids = {"dept": dept.id, "employee": employee.id}
    try:
        yield ids
    finally:
        with SessionLocal() as db:
            db.execute(delete(StaffAction).where(StaffAction.created_by == CREATOR))
            db.execute(delete(AdvanceRequest).where(AdvanceRequest.created_by == CREATOR))
            db.execute(delete(Employee).where(Employee.code.like("G8M-%")))
            db.execute(delete(Department).where(Department.name == "G8M Dept"))
            db.commit()


def test_monthly_pdf_advances_section_keeps_request_date_basis(synthetic):
    with SessionLocal() as db:
        db.add_all([
            AdvanceRequest(
                employee_id=synthetic["employee"], advance_type="regular",
                amount=Decimal("54321"), salary_basis=Decimal("5000"),
                request_date=date(2026, 11, 5), payroll_month=date(2026, 12, 1),
                status="approved", reason="synthetic", created_by=CREATOR,
            ),
            AdvanceRequest(
                employee_id=synthetic["employee"], advance_type="regular",
                amount=Decimal("12345"), salary_basis=Decimal("5000"),
                request_date=date(2026, 10, 20), payroll_month=date(2026, 11, 1),
                status="deducted", reason="synthetic", created_by=CREATOR,
            ),
        ])
        db.commit()
        pdf = build_monthly_pdf(db, MONTH, {5}, language="ar")
    text = _pdf_text(pdf)
    assert "54,321" in text            # requested in November: shown in the November report
    assert "12,345" not in text        # requested in October, deducted in November: not shown


def test_monthly_pdf_leave_sections_wire_monthly_clipping(synthetic, monkeypatch):
    """Mutation survivor pin: build_monthly_pdf must switch its leave sections
    to monthly clipping (days of each month shown in that month); no existing
    test reached that wiring line through build_monthly_pdf."""
    import app.report_builder as rb

    seen = []
    real_build_report = rb.build_report

    def spy(db, selection, *a, **k):
        if selection.report_type == "leave":
            seen.append(selection.monthly_leave_clipping)
        return real_build_report(db, selection, *a, **k)

    monkeypatch.setattr(rb, "build_report", spy)
    with SessionLocal() as db:
        build_monthly_pdf(db, MONTH, {7}, language="ar")
    assert len(seen) == 3  # confirmed / draft / cancelled sections
    assert all(seen)


def test_monthly_pdf_staff_actions_section_keeps_entry_month_basis(synthetic):
    with SessionLocal() as db:
        db.add_all([
            StaffAction(
                employee_id=synthetic["employee"], kind="reward", category="general",
                title="G8M ACTION ENTERED IN MONTH", is_financial=True,
                amount=Decimal("111"), payroll_month=date(2026, 10, 1),
                reason="synthetic", status="approved", created_by=CREATOR,
                created_at=datetime(2026, 11, 10, 12, 0, tzinfo=CAIRO_TZ),
            ),
            StaffAction(
                employee_id=synthetic["employee"], kind="sanction", category="general",
                title="G8M ACTION ENTERED PRIOR MONTH", is_financial=True,
                amount=Decimal("55"), payroll_month=date(2026, 11, 1),
                reason="synthetic", status="approved", created_by=CREATOR,
                created_at=datetime(2026, 10, 15, 12, 0, tzinfo=CAIRO_TZ),
            ),
        ])
        db.commit()
        pdf = build_monthly_pdf(db, MONTH, {6}, language="ar")
    text = _pdf_text(pdf)
    assert "G8MACTIONENTEREDINMONTH" in text
    assert "G8MACTIONENTEREDPRIORMONTH" not in text

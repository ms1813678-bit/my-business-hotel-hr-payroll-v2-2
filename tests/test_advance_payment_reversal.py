"""A payment confirmation that never happened can be reversed (Main, 10 Dec 2026).

mark_advance_paid moved the request to paid and fixed its installments, and nothing reversed it: HR confirming a
payment that never happened left the employee paying an installment every month for good, and a wrong payment date put
the first deduction in the wrong month with no way to correct it.
"""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.advance_workflow import reverse_advance_payment
from app.db import Base
from app.models import AdvanceInstallment, AdvanceRequest, AuditLog, Department, Employee


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with Session(engine, autoflush=False) as session:
        session.add(Department(name="Reception", active=True))
        session.flush()
        session.add(Employee(code="E1", full_name="A", department_id=1, position="p", hire_date=date(2025, 1, 1),
                             basic_salary=Decimal("6000"), daily_hours=Decimal("8")))
        session.flush()
        request = AdvanceRequest(employee_id=1, request_date=date(2026, 11, 1), payroll_month=date(2026, 11, 1),
                                 amount=Decimal("3000.00"), advance_type="installment", status="paid",
                                 salary_basis=Decimal("6000"), ordinary_percent_snapshot=Decimal("50"),
                                 exceptional_percent_snapshot=Decimal("75"), paid_date=date(2026, 11, 2),
                                 paid_by="hr", reason="سلفة لظرف طارئ", created_by="hr")
        session.add(request)
        session.flush()
        for number, month in ((1, date(2026, 11, 1)), (2, date(2026, 12, 1)), (3, date(2027, 1, 1))):
            session.add(AdvanceInstallment(advance_request_id=request.id, installment_number=number,
                                           amount=Decimal("1000.00"), payroll_month=month,
                                           scheduled_payment_date=month.replace(day=5), status="scheduled",
                                           created_at=datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)))
        session.flush()
        yield session, request


def test_a_paid_advance_goes_back_to_approved_and_its_schedule_is_free(db):
    session, request = db
    reverse_advance_payment(session, request, "hr", reason="الفلوس مااتسلّمتش، اتسجلت بالغلط")
    session.flush()
    assert request.status == "approved"
    assert request.paid_date is None and request.paid_by is None
    rows = session.scalars(select(AdvanceInstallment).where(
        AdvanceInstallment.advance_request_id == request.id)).all()
    assert [row.status for row in rows] == ["scheduled"] * 3


def test_the_reversal_is_audited_with_its_reason(db):
    session, request = db
    reverse_advance_payment(session, request, "hr", reason="تاريخ صرف غلط")
    session.flush()
    audit = session.scalar(select(AuditLog).where(AuditLog.action == "advance_payment_reversed"))
    assert audit is not None and "تاريخ صرف غلط" in audit.reason
    assert audit.old_value == "paid" and audit.new_value == "approved"


def test_an_installment_taken_by_payroll_blocks_the_reversal(db):
    session, request = db
    first = session.scalar(select(AdvanceInstallment).where(
        AdvanceInstallment.advance_request_id == request.id, AdvanceInstallment.installment_number == 1))
    first.status = "applied"
    first.applied_payroll_run_id = 7
    session.flush()
    with pytest.raises(ValueError) as refusal:
        reverse_advance_payment(session, request, "hr", reason="غلط")
    assert "already deducted by payroll" in str(refusal.value)
    assert request.status == "paid"


def test_a_reason_is_required_and_only_a_paid_advance_reverses(db):
    session, request = db
    with pytest.raises(ValueError):
        reverse_advance_payment(session, request, "hr", reason="   ")
    request.status = "approved"
    session.flush()
    with pytest.raises(ValueError):
        reverse_advance_payment(session, request, "hr", reason="غلط")


def test_the_advances_page_offers_the_reversal_and_names_its_refusals():
    import pathlib
    page = pathlib.Path("app/templates/advances.html").read_text(encoding="utf-8")
    assert "/reverse-payment" in page and 'name="reason"' in page
    for code in ("reverse_reason", "reverse_applied", "reverse_state"):
        assert code in page

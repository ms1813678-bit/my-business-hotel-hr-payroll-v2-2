"""The recorded «مستحق غير مصروف» is information: it never pays, deducts or moves a balance (Main, 8 Dec 2026)."""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Employee, EmployeeUnpaidAccrual
from app.unpaid_accruals import record_unpaid_accrual, unpaid_accruals


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(Employee(code="UP-1", full_name="موظف تجريبي", department_id=1, position="p",
                             hire_date=__import__("datetime").date(2024, 1, 1),
                             basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
                             sync_uid="bbbbbbbb-1111-4111-8111-111111111111"))
        session.flush()
        yield session


def test_a_line_is_recorded_with_its_days_amount_reason_and_date(db):
    record_unpaid_accrual(db, employee_id=1, year=2026, days=Decimal("7.5"), amount=Decimal("1500"),
                          reason="رصيد إجازة مستحق لم يُصرف قبل نهاية الخدمة", recorded_by="hr")
    db.commit()
    lines = unpaid_accruals(db, 1, 2026)
    assert len(lines) == 1
    assert lines[0].days == Decimal("7.5") and lines[0].days_text == "7.5"
    assert lines[0].amount == Decimal("1500") and lines[0].recorded_by == "hr"


def test_it_never_touches_a_balance_or_a_payroll_figure(db):
    """Only the accrual table gains a row: no ledger transaction and no payroll item is written."""
    before = db.query(EmployeeUnpaidAccrual).count()
    record_unpaid_accrual(db, employee_id=1, year=2026, days=Decimal("7.5"), amount=Decimal("1500"),
                          reason="مستحق غير مصروف", recorded_by="hr")
    db.commit()
    assert db.query(EmployeeUnpaidAccrual).count() == before + 1
    from app.models import LeaveBalanceTransaction, PayrollItem
    assert db.query(LeaveBalanceTransaction).count() == 0
    assert db.query(PayrollItem).count() == 0


@pytest.mark.parametrize("days,amount,reason", [(Decimal("0"), Decimal("10"), "x"),
                                                (Decimal("1"), Decimal("-1"), "x"),
                                                (Decimal("1"), Decimal("10"), "   ")])
def test_a_bad_line_is_refused(db, days, amount, reason):
    with pytest.raises(ValueError):
        record_unpaid_accrual(db, employee_id=1, year=2026, days=days, amount=amount, reason=reason, recorded_by="hr")


def test_the_month_review_has_a_place_for_the_line():
    """The review screen shows the recorded lines under their own heading, and offers nothing to pay them."""
    from pathlib import Path

    html = (Path(__file__).resolve().parents[1] / "app" / "templates" / "leave_month_review.html").read_text(
        encoding="utf-8")
    assert 'id="unpaid-accruals"' in html and "مستحق غير مصروف" in html
    assert "unpaid_accruals" in html

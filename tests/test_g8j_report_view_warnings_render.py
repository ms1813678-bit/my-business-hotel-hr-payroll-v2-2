"""Render test: the HTML report view shows the pending-advances and
draft-actions warning notes, translated per UI language (reviewer 2 gap on the
gap-1 patch). Data-level warning composition is covered in
tests/test_g8a_section_warnings_pg.py; this file covers the template branches
in app/templates/report_view.html through the real route + translate middleware.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.dependencies import get_current_admin
from app.main import app
from app.models import (
    CAIRO_TZ,
    AdminAccount,
    AdvanceRequest,
    Department,
    Employee,
    StaffAction,
)

PERIOD = {"period": "custom", "start_date": "2026-11-01", "end_date": "2026-11-30"}

ADVANCES_WARNING = {
    "ar": "طلب سلفة معلق بانتظار الاعتماد في الفترة.",
    "en": "advance request(s) in the period still pending approval.",
    "zh": "个预支申请在期间内仍待批准。",
}
DRAFT_ACTIONS_WARNING = {
    "ar": "إجراء مسودة غير معتمد في الفترة لا يدخل في المبالغ المعتمدة.",
    "en": "draft staff action(s) in the period, not approved and excluded from approved totals.",
    "zh": "条草稿人事记录在期间内未获批准，不计入已批准金额。",
}


def _engine_with_data():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        department = Department(name="G8W قسم", active=True)
        db.add(department)
        db.flush()
        employee = Employee(
            code="G8W-0001", full_name="موظف اختبار التحذيرات G8W",
            department_id=department.id, position="موظف",
            hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        db.add(AdvanceRequest(
            employee_id=employee.id, advance_type="regular", amount=Decimal("500"),
            salary_basis=Decimal("6000"), request_date=date(2026, 11, 17),
            payroll_month=date(2026, 11, 1), status="pending",
            reason="g8w", created_by="g8w",
        ))
        db.add(StaffAction(
            employee_id=employee.id, kind="reward", category="general",
            title="G8W draft reward", is_financial=False, amount=None,
            payroll_month=None, reason="g8w", status="draft", created_by="g8w",
            created_at=datetime(2026, 11, 15, 12, 0, tzinfo=CAIRO_TZ),
        ))
    return engine, factory


def _view(factory, report_type, language):
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(
        username="g8w-admin", active=True
    )
    try:
        with TestClient(app) as client:
            if language != "ar":
                client.cookies.set("my_hr_language", language)
            return client.get(
                "/reports/view",
                params={
                    "report_type": report_type,
                    "fields": ["emp_name", "emp_code"],
                    **PERIOD,
                },
            )
    finally:
        app.dependency_overrides.clear()


@pytest.fixture()
def factory(monkeypatch):
    engine, factory = _engine_with_data()
    monkeypatch.setattr("app.main.SessionLocal", factory)
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_advances_view_renders_pending_warning(factory, language):
    response = _view(factory, "advances", language)
    assert response.status_code == 200
    assert ADVANCES_WARNING[language] in response.text
    assert DRAFT_ACTIONS_WARNING[language] not in response.text


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_staff_actions_view_renders_draft_warning(factory, language):
    response = _view(factory, "staff_actions", language)
    assert response.status_code == 200
    assert DRAFT_ACTIONS_WARNING[language] in response.text
    assert ADVANCES_WARNING[language] not in response.text


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_view_omits_warning_without_matching_records(factory, language):
    """Control: a period with no pending/draft records renders no warning."""
    # Query a period before the seeded records (October).
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(
        username="g8w-admin", active=True
    )
    try:
        with TestClient(app) as client:
            if language != "ar":
                client.cookies.set("my_hr_language", language)
            advances = client.get(
                "/reports/view",
                params={
                    "report_type": "advances", "fields": ["emp_name"],
                    "period": "custom", "start_date": "2026-10-01", "end_date": "2026-10-31",
                },
            )
            actions = client.get(
                "/reports/view",
                params={
                    "report_type": "staff_actions", "fields": ["emp_name"],
                    "period": "custom", "start_date": "2026-10-01", "end_date": "2026-10-31",
                },
            )
    finally:
        app.dependency_overrides.clear()
    assert advances.status_code == 200 and ADVANCES_WARNING[language] not in advances.text
    assert actions.status_code == 200 and DRAFT_ACTIONS_WARNING[language] not in actions.text


TOTALS_DRAFT_LABEL = {
    "ar": "إجمالي الإجراءات المعروضة (يشمل المسودات)",
    "en": "Total actions shown (includes drafts)",
    "zh": "显示的操作合计（含草稿）",
}
TOTALS_PLAIN_LABEL = {"ar": "الإجمالي", "en": "Total", "zh": "总计"}


def _totals_row(html):
    import re
    match = re.search(r'<tr class="totals-row">.*?</tr>', html, re.S)
    assert match is not None, "the page printed no totals row"
    return match.group(0)


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_totals_row_carries_the_drafts_label_when_the_sheet_shows_a_draft(factory, language):
    """The label reached the PDF and both workbooks but the page printed a fixed «الإجمالي», so the total row stood
    with nothing saying what it was (Muse's review of d8f8ab6 through Main, 9 Dec 2026)."""
    response = _view(factory, "staff_actions", language)
    assert response.status_code == 200
    assert TOTALS_DRAFT_LABEL[language] in _totals_row(response.text)


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_totals_row_stays_plain_when_the_sheet_shows_no_draft(factory, language):
    """The same sheet with its action approved: no draft, so the row keeps the plain «الإجمالي»."""
    with factory.begin() as db:
        action = db.query(StaffAction).one()
        action.status = "approved"
    response = _view(factory, "staff_actions", language)
    assert response.status_code == 200
    row = _totals_row(response.text)
    assert TOTALS_PLAIN_LABEL[language] in row
    assert TOTALS_DRAFT_LABEL[language] not in row

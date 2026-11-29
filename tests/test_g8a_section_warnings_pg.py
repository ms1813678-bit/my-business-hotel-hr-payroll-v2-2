"""Item 8أ (real PostgreSQL, synthetic data only): the section warnings batch.

The monthly/custom advances, leave and staff-actions sections used to emit no
warnings at all; the accepted report design includes missing-data warnings.
This pins the extended scope: each section warns about its own pending/draft
rows, the warning text translates fully under EN/ZH, and a drafts-only monthly
leave section does not warn about the drafts it lists by design.
"""
from datetime import date, datetime
from decimal import Decimal
import re

import pytest
from sqlalchemy import delete, select

from app.db import SessionLocal, engine
from app.models import (
    CAIRO_TZ,
    AdvanceRequest,
    Department,
    Employee,
    LeaveRecord,
    LeaveType,
    StaffAction,
)
from app.report_builder import ReportSelection, _warning_text_ar, build_report

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql" or engine.url.host not in {"127.0.0.1", "localhost"},
    reason="8أ section-warning pins run on the real loopback PostgreSQL only",
)

CREATOR = "g8w-synthetic"
ARABIC = re.compile(r"[\u0600-\u06ff]")


def _selection(report_type, start=date(2026, 11, 1), end=date(2026, 11, 30), **overrides):
    selection = ReportSelection(
        report_type=report_type,
        period_choice="custom",
        start_date=start,
        end_date=end,
        employee_status="all",
    )
    for key, value in overrides.items():
        setattr(selection, key, value)
    return selection


@pytest.fixture()
def synthetic():
    with SessionLocal() as db:
        dept = Department(name="G8W Dept", active=True)
        db.add(dept)
        db.flush()
        employee = Employee(
            code="G8W-0001", full_name="G8W Synthetic Employee", department_id=dept.id,
            position="synthetic", hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
        )
        leave_type = LeaveType(code="G8W", name_ar="G8W نوع", name_en="G8W type", is_paid=True)
        db.add_all([employee, leave_type])
        db.commit()
        ids = {"dept": dept.id, "employee": employee.id, "leave_type": leave_type.id}
    try:
        yield ids
    finally:
        with SessionLocal() as db:
            db.execute(delete(StaffAction).where(StaffAction.created_by == CREATOR))
            db.execute(delete(AdvanceRequest).where(AdvanceRequest.created_by == CREATOR))
            db.execute(delete(LeaveRecord).where(LeaveRecord.created_by == CREATOR))
            db.execute(delete(LeaveType).where(LeaveType.code == "G8W"))
            db.execute(delete(Employee).where(Employee.code.like("G8W-%")))
            db.execute(delete(Department).where(Department.name == "G8W Dept"))
            db.commit()


def test_advances_section_warns_about_pending_requests(synthetic):
    with SessionLocal() as db:
        db.add_all([
            AdvanceRequest(
                employee_id=synthetic["employee"], advance_type="regular",
                amount=Decimal("100"), salary_basis=Decimal("5000"),
                request_date=date(2026, 11, 10), payroll_month=date(2026, 11, 1),
                status="pending", reason="synthetic", created_by=CREATOR,
            ),
            AdvanceRequest(
                employee_id=synthetic["employee"], advance_type="regular",
                amount=Decimal("200"), salary_basis=Decimal("5000"),
                request_date=date(2026, 11, 12), payroll_month=date(2026, 11, 1),
                status="approved", reason="synthetic", created_by=CREATOR,
            ),
        ])
        db.commit()
        result = build_report(db, _selection("advances"))
    assert result.warnings == [{"kind": "pending_advances", "count": 1, "details": ""}]


def test_leave_section_warns_about_drafts_only_when_listing_all_statuses(synthetic):
    def seed(db):
        db.add_all([
            LeaveRecord(
                employee_id=synthetic["employee"], leave_type_id=synthetic["leave_type"],
                start_date=date(2026, 11, 3), end_date=date(2026, 11, 4),
                calendar_days=2, charged_days=Decimal("2"), reason="synthetic",
                status="draft", created_by=CREATOR,
            ),
            LeaveRecord(
                employee_id=synthetic["employee"], leave_type_id=synthetic["leave_type"],
                start_date=date(2026, 11, 10), end_date=date(2026, 11, 10),
                calendar_days=1, charged_days=Decimal("1"), reason="synthetic",
                status="confirmed", created_by=CREATOR,
            ),
        ])
        db.commit()

    with SessionLocal() as db:
        seed(db)
        all_statuses = build_report(db, _selection("leave"))
        drafts_only = build_report(db, _selection("leave", monthly_leave_status="draft"))
    assert all_statuses.warnings == [{"kind": "draft_leave", "count": 1, "details": ""}]
    assert drafts_only.warnings == []


def test_staff_actions_section_warns_about_drafts(synthetic):
    with SessionLocal() as db:
        db.add_all([
            StaffAction(
                employee_id=synthetic["employee"], kind="reward", category="general",
                title="G8W draft action", is_financial=False, reason="synthetic",
                status="draft", created_by=CREATOR,
                created_at=datetime(2026, 11, 5, 10, 0, tzinfo=CAIRO_TZ),
            ),
            StaffAction(
                employee_id=synthetic["employee"], kind="sanction", category="general",
                title="G8W approved action", is_financial=False, reason="synthetic",
                status="approved", created_by=CREATOR,
                created_at=datetime(2026, 11, 6, 10, 0, tzinfo=CAIRO_TZ),
            ),
        ])
        db.commit()
        result = build_report(db, _selection("staff_actions"))
    assert result.warnings == [{"kind": "draft_actions", "count": 1, "details": ""}]


def test_new_warning_texts_translate_fully_under_en_and_zh():
    for kind in ("pending_advances", "draft_leave", "draft_actions"):
        for language in ("en", "zh"):
            text = _warning_text_ar({"kind": kind, "count": 3, "details": ""}, language)
            assert text.startswith("3 "), (kind, language, text)
            assert not ARABIC.search(text), (kind, language, text)

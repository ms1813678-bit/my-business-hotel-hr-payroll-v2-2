"""Acceptance tests for HR-only employee sanctions and rewards."""
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import (
    AdminAccount,
    AuditLog,
    Department,
    Employee,
    EmployeeCodeCounter,
    StaffAction,
)
from app.security import hash_password
from tests.shared_test_db import file_backed_engine


@pytest.fixture()
def staff_action_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_staff_actions_routes.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        admin = AdminAccount(
            username="staff-action-admin",
            password_hash=hash_password("Staff-Action-Test-Password-123!"),
            active=True,
        )
        department = Department(name="Staff Action Test Department", active=True)
        db.add_all([admin, department, EmployeeCodeCounter(id=1, last_number=0)])
        db.flush()
        employee = Employee(
            code="MY-TEST-ACT-0001",
            full_name="Synthetic Staff Action Employee",
            department_id=department.id,
            position="Test Position",
            hire_date=date(2024, 1, 1),
            status="active",
            basic_salary=Decimal("5000.00"),
            daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.commit()
        employee_id = employee.id

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as client:
            client.test_employee_id = employee_id
            client.test_session_factory = factory
            yield client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def login(client):
    page = client.get("/login")
    response = client.post(
        "/login",
        data={
            "username": "staff-action-admin",
            "password": "Staff-Action-Test-Password-123!",
            "csrf_token": csrf(page),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_financial_sanction_requires_approval_and_employee_acknowledgement(staff_action_client):
    client = staff_action_client
    assert client.get("/staff-actions").status_code == 401
    login(client)
    token = csrf(client.get("/staff-actions"))

    created = client.post(
        "/staff-actions",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "kind": "sanction",
            "category": "salary_deduction",
            "title": "Synthetic salary deduction",
            "is_financial": "yes",
            "amount": "250.00",
            "payroll_month": "2026-12-01",
            "reason": "Synthetic documented reason",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    with client.test_session_factory() as db:
        item = db.scalar(select(StaffAction))
        action_id = item.id
        assert item.status == "draft"
        assert item.amount == Decimal("250.00")
        assert item.payroll_month == date(2026, 12, 1)
        assert item.acknowledgement_status == "pending"

    # Employee acknowledgement cannot be recorded before HR approval.
    early_ack = client.post(
        f"/staff-actions/{action_id}/acknowledgement",
        data={"csrf_token": token, "status": "viewed", "note": ""},
        follow_redirects=False,
    )
    assert early_ack.status_code == 303
    assert "error=ack" in early_ack.headers["location"]

    approved = client.post(
        f"/staff-actions/{action_id}/approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert approved.status_code == 303

    ack = client.post(
        f"/staff-actions/{action_id}/acknowledgement",
        data={
            "csrf_token": token,
            "status": "viewed",
            "note": "Employee reviewed the printed notice.",
        },
        follow_redirects=False,
    )
    assert ack.status_code == 303

    with client.test_session_factory() as db:
        item = db.get(StaffAction, action_id)
        assert item.status == "approved"
        assert item.acknowledgement_status == "viewed"
        assert item.acknowledgement_recorded_by == "staff-action-admin"
        assert item.acknowledgement_at is not None
        assert item.payroll_applied_at is None
        actions = db.scalars(select(AuditLog.action)).all()
        assert "sanction_created" in actions
        assert "sanction_approved" in actions
        assert "employee_action_acknowledgement_recorded" in actions


def test_nonfinancial_reward_does_not_create_payroll_amount(staff_action_client):
    client = staff_action_client
    login(client)
    token = csrf(client.get("/staff-actions"))
    response = client.post(
        "/staff-actions",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "kind": "reward",
            "category": "certificate",
            "title": "Certificate of appreciation",
            "reason": "Synthetic performance recognition",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    with client.test_session_factory() as db:
        item = db.scalar(select(StaffAction))
        assert item.kind == "reward"
        assert item.is_financial is False
        assert item.amount is None
        assert item.payroll_month is None


def test_financial_reward_requires_manual_amount_and_payroll_month(staff_action_client):
    client = staff_action_client
    login(client)
    token = csrf(client.get("/staff-actions"))
    response = client.post(
        "/staff-actions",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "kind": "reward",
            "category": "financial_reward",
            "title": "Financial reward",
            "reason": "Synthetic reward reason",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=create" in response.headers["location"]
    with client.test_session_factory() as db:
        assert db.scalars(select(StaffAction)).all() == []


def test_staff_action_mutations_require_csrf(staff_action_client):
    client = staff_action_client
    assert client.post("/staff-actions", data={}).status_code == 403
    login(client)
    assert client.post("/staff-actions/1/approve", data={}).status_code == 403

def test_duplicate_active_financial_action_is_rejected(staff_action_client):
    client = staff_action_client
    login(client)
    token = csrf(client.get("/staff-actions"))
    payload = {
        "csrf_token": token,
        "employee_id": client.test_employee_id,
        "kind": "sanction",
        "category": "salary_deduction",
        "title": "Duplicate protection test",
        "is_financial": "yes",
        "amount": "125.00",
        "payroll_month": "2026-12-01",
        "reason": "Synthetic duplicate prevention",
    }

    first = client.post("/staff-actions", data=payload, follow_redirects=False)
    second = client.post("/staff-actions", data=payload, follow_redirects=False)

    assert first.status_code == 303
    assert second.status_code == 303
    assert "error=create" in second.headers["location"]

    with client.test_session_factory() as db:
        actions = db.scalars(select(StaffAction)).all()
        assert len(actions) == 1
        assert actions[0].amount == Decimal("125.00")


def test_staff_action_approval_rejects_inactive_employee(staff_action_client):
    from app.staff_actions_workflow import approve_staff_action

    client = staff_action_client
    login(client)
    token = csrf(client.get("/staff-actions"))
    response = client.post(
        "/staff-actions",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "kind": "reward",
            "category": "certificate",
            "title": "Pending certificate",
            "reason": "Synthetic approval guard",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    with client.test_session_factory() as db:
        item = db.scalar(select(StaffAction))
        item_id = item.id
        employee = db.get(Employee, client.test_employee_id)
        employee.status = "archived"
        db.commit()
        item = db.get(StaffAction, item_id)
        with pytest.raises(ValueError, match="employee is not active"):
            approve_staff_action(db, item, "staff-action-admin")
        db.rollback()

    with client.test_session_factory() as db:
        assert db.get(StaffAction, item_id).status == "draft"



def test_category_renders_arabic_label_not_raw_key(staff_action_client):
    client = staff_action_client
    login(client)
    token = csrf(client.get("/staff-actions"))
    created = client.post(
        "/staff-actions",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "kind": "sanction",
            "category": "salary_deduction",
            "title": "Synthetic label rendering check",
            "reason": "Synthetic documented reason",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    page = client.get("/staff-actions")
    assert page.status_code == 200
    assert "خصم من الراتب" in page.text
    assert ">salary_deduction<" not in page.text

    page_en = client.get("/staff-actions", cookies={"my_hr_language": "en"})
    assert "Salary Deduction" in page_en.text
    assert ">salary_deduction<" not in page_en.text

    page_zh = client.get("/staff-actions", cookies={"my_hr_language": "zh"})
    assert "工资扣款" in page_zh.text


def test_attendance_adjustment_form_route_creates_a_labelled_draft(staff_action_client):
    from app.open_month import first_of_month, today_cairo
    from app.models import StaffAction
    from sqlalchemy import select as _sel
    client = staff_action_client
    login(client)
    cur = first_of_month(today_cairo())
    prev = date(cur.year - 1, 12, 1) if cur.month == 1 else date(cur.year, cur.month - 1, 1)
    page = client.get("/staff-actions")
    assert "attendance-adjustment" in page.text
    token = csrf(page)
    ok = client.post(
        "/staff-actions/attendance-adjustment",
        data={"csrf_token": token, "employee_id": client.test_employee_id, "attendance_month": prev.strftime("%Y-%m"),
              "adjustment": "overpaid", "days": "1", "amount": "", "reason": "Synthetic wrong day"},
        follow_redirects=False,
    )
    assert ok.status_code == 303 and "adjusted=1" in ok.headers["location"]
    with client.test_session_factory() as db:
        row = db.scalars(_sel(StaffAction).where(StaffAction.employee_id == client.test_employee_id,
                                                 StaffAction.category == "attendance_adjustment")).one()
        assert row.status == "draft" and row.retroactive_for_month == prev and row.payroll_month >= cur
    bad = client.post(
        "/staff-actions/attendance-adjustment",
        data={"csrf_token": token, "employee_id": client.test_employee_id, "attendance_month": cur.strftime("%Y-%m"),
              "adjustment": "overpaid", "days": "1", "reason": "x"},
        follow_redirects=False,
    )
    assert "error=adjust" in bad.headers["location"]
    nocsrf = client.post("/staff-actions/attendance-adjustment", data={"employee_id": client.test_employee_id},
                         follow_redirects=False)
    assert nocsrf.status_code in (400, 403)
    for lang, word in (("en", "Attendance adjustment after the month is closed"), ("zh", "月份关闭后的考勤调整")):
        assert word in client.get("/staff-actions", cookies={"my_hr_language": lang}).text


def test_attendance_adjustment_refund_takes_the_wrong_days_as_rows(staff_action_client):
    """Item 3: a refund lists the wrong days themselves; the form sends no count and no amount."""
    from app.open_month import first_of_month, today_cairo
    client = staff_action_client
    login(client)
    cur = first_of_month(today_cairo())
    prev = date(cur.year - 1, 12, 1) if cur.month == 1 else date(cur.year, cur.month - 1, 1)
    token = csrf(client.get("/staff-actions"))
    posted = client.post(
        "/staff-actions/attendance-adjustment",
        data={"csrf_token": token, "employee_id": client.test_employee_id,
              "attendance_month": prev.strftime("%Y-%m"), "adjustment": "missed",
              "day_date": [prev.replace(day=3).isoformat(), prev.replace(day=4).isoformat()],
              "reason": "Synthetic wrong days"},
        follow_redirects=False,
    )
    # The route accepts the rows (no 422 for a missing count). This fixture has no approved payroll
    # item for that month, so the workflow refuses it — that refusal is the proof the rows arrived.
    assert posted.status_code == 303
    # A refund has no half days and its own banner lines, never the count-based one (4 Dec 2026).
    assert "error=refund" in posted.headers["location"]
    for token, text in (("refund", "تعذر تسجيل الاسترداد"),
                        ("refund_no_absence", "مفيش مبلغ يترجع"),
                        ("refund_exceeds", "أكبر من أيام الغياب")):
        page = client.get(f"/staff-actions?error={token}").text
        assert text in page and "أنصاف أيام" not in page.split("attendance-adjustment")[0]


def test_attendance_adjustment_form_shows_a_row_per_day_and_keeps_the_count_for_a_deduction(staff_action_client):
    client = staff_action_client
    login(client)
    page = client.get("/staff-actions")
    assert page.status_code == 200
    assert 'id="adj-days-body"' in page.text and 'name="day_date"' in page.text
    assert "+ إضافة يوم آخر" in page.text
    assert 'id="adj-day-count"' in page.text and 'id="adj-day-total"' in page.text
    assert 'id="adj-count-mode"' in page.text and 'name="days"' in page.text


def test_a_carried_advance_row_reads_in_the_page_language(staff_action_client):
    """The row is written by payroll, not typed by HR, so its title and reason come from the catalog."""
    from app.payroll_workflow import CARRIED_ADVANCE_REASON, CARRIED_ADVANCE_TITLE
    client = staff_action_client
    login(client)
    with client.test_session_factory() as db:
        db.add(StaffAction(employee_id=client.test_employee_id, kind="reward", category="financial_reward",
                           title=CARRIED_ADVANCE_TITLE, is_financial=True, amount=Decimal("100.00"),
                           payroll_month=date(2026, 12, 1), retroactive_for_month=date(2026, 11, 1),
                           reason=CARRIED_ADVANCE_REASON, status="approved", created_by="synthetic",
                           approved_by="synthetic"))
        db.commit()
    arabic = client.get("/staff-actions").text
    assert CARRIED_ADVANCE_TITLE in arabic
    assert "11/2026" in arabic
    assert CARRIED_ADVANCE_REASON in arabic
    client.get("/language/en")
    english = client.get("/staff-actions").text
    assert "Carried advance difference from the payroll of" in english
    assert CARRIED_ADVANCE_TITLE not in english
    assert CARRIED_ADVANCE_REASON not in english

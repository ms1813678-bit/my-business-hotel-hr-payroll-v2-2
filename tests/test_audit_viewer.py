"""Audit log viewer: access control, listing, filters, pagination."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, AuditLog
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Audit-Test-Password-123!"


@pytest.fixture()
def client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_audit_viewer.db")
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with session_factory() as db:
        db.add(AdminAccount(username="audit-admin", password_hash=hash_password(PASSWORD), active=True))
        db.commit()

    def override_get_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", session_factory)
    try:
        with TestClient(app) as test_client:
            test_client.test_session_factory = session_factory
            yield test_client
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
        data={"username": "audit-admin", "password": PASSWORD, "csrf_token": csrf(page)},
        follow_redirects=False,
    )
    assert response.status_code == 303


def seed_entries(client, count, action="payroll_run_approved", entity_type="payroll_run"):
    with client.test_session_factory() as db:
        base = datetime.now(timezone.utc) - timedelta(hours=1)
        for index in range(count):
            db.add(AuditLog(
                actor="audit-admin",
                action=action,
                entity_type=entity_type,
                entity_id=f"RUN-{index:03d}",
                reason=f"سبب رقم {index}",
                created_at=base + timedelta(minutes=index),
            ))
        db.commit()


def test_audit_page_requires_admin(client):
    assert client.get("/settings/audit").status_code == 401
    login(client)
    assert client.get("/settings/audit").status_code == 200


def test_audit_page_lists_entries_with_arabic_labels(client):
    login(client)
    seed_entries(client, 3)
    page = client.get("/settings/audit")
    assert page.status_code == 200
    assert "اعتماد مسير رواتب" in page.text
    assert "مسير رواتب" in page.text
    assert "RUN-002" in page.text
    assert "سبب رقم 1" in page.text


def test_audit_search_and_entity_filter(client):
    login(client)
    seed_entries(client, 2, action="employee_created", entity_type="employee")
    seed_entries(client, 2, action="payroll_run_approved", entity_type="payroll_run")
    page = client.get("/settings/audit", params={"entity_type": "employee"})
    assert "إضافة موظف" in page.text
    assert "اعتماد مسير رواتب" not in page.text
    page = client.get("/settings/audit", params={"q": "RUN-001"})
    assert "RUN-001" in page.text
    assert "RUN-000" not in page.text


def test_audit_date_filter(client):
    login(client)
    with client.test_session_factory() as db:
        db.add(AuditLog(
            actor="audit-admin", action="department_created", entity_type="department",
            entity_id="OLD-1", created_at=datetime(2026, 1, 5, tzinfo=timezone.utc),
        ))
        db.add(AuditLog(
            actor="audit-admin", action="department_updated", entity_type="department",
            entity_id="NEW-1", created_at=datetime.now(timezone.utc),
        ))
        db.commit()
    page = client.get("/settings/audit", params={"from_date": "2026-06-01"})
    assert "NEW-1" in page.text
    assert "OLD-1" not in page.text
    page = client.get("/settings/audit", params={"to_date": "2026-02-01"})
    assert "OLD-1" in page.text
    assert "NEW-1" not in page.text


def test_audit_pagination(client):
    login(client)
    seed_entries(client, 120)
    page_one = client.get("/settings/audit")
    assert "RUN-119" in page_one.text
    assert "RUN-070" in page_one.text
    assert "RUN-069" not in page_one.text
    page_three = client.get("/settings/audit", params={"page": 3})
    assert "RUN-019" in page_three.text
    assert "RUN-000" in page_three.text


def test_audit_pagination_links_keep_the_filter_encoded(client):
    """A filter containing & must survive into the paging links, or page two loses it."""
    login(client)
    with client.test_session_factory() as db:
        base = datetime.now(timezone.utc) - timedelta(hours=1)
        for index in range(120):
            db.add(AuditLog(actor="audit-admin", action="payroll_run_approved",
                            entity_type="payroll_run", entity_id=f"ENC-{index:03d}",
                            reason="A&B row", created_at=base + timedelta(minutes=index)))
        db.commit()
    page = client.get("/settings/audit", params={"q": "A&B"})
    assert page.status_code == 200
    assert "q=A%26B" in page.text


def test_viewed_acknowledgement_has_an_arabic_label():
    """Decision 22: 'viewed' used to show in English inside the Arabic screen."""
    from app.audit_display import STATUS_LABELS_AR
    assert STATUS_LABELS_AR["viewed"] == "تم الاطلاع"


def test_a_national_id_never_reaches_the_audit_log_or_the_finance_audit_page(client):
    """The whole path from the screen: an employee asks for a national-ID correction, HR approves it, and neither the
    audit rows nor the finance audit page may hold the number.

    Measured on the real routes, because the writers that leaked were on this path and a text search over the source
    could not see them (review of 11 Dec 2026)."""
    from datetime import date

    from app.models import Department, Employee, EmployeeDataChangeRequest
    from app.open_month import today_cairo
    from app.security import hash_password as _hash

    old_id, new_id = "29001011234567", "29001011234568"
    login(client)
    with client.test_session_factory.begin() as db:
        department = Department(name="Synthetic audit department", active=True)
        db.add(department)
        db.flush()
        employee = Employee(code="SYN-AUD-1", full_name="موظف سجل", department_id=department.id,
                            position="Synthetic", hire_date=date(2020, 1, 1), status="active",
                            basic_salary=5000, daily_hours=8, national_id=old_id, nationality="egyptian")
        db.add(employee)
        db.flush()
        employee_id = employee.id

    token = csrf(client.get("/employees"))
    asked = client.post(f"/employees/{employee_id}/data-change-requests",
                        data={"csrf_token": token, "field_name": "national_id",
                              "requested_value": new_id, "request_reason": "تصحيح الرقم القومي"},
                        follow_redirects=False)
    assert asked.status_code == 303, asked.text
    with client.test_session_factory() as db:
        request_id = db.scalar(select(EmployeeDataChangeRequest.id).where(
            EmployeeDataChangeRequest.employee_id == employee_id))

    token = csrf(client.get("/employees"))
    approved = client.post(f"/employee-data-change-requests/{request_id}/review",
                           data={"csrf_token": token, "decision": "apply",
                                 "decision_reason": "الرقم الصحيح", "effective_date": today_cairo().isoformat()},
                           follow_redirects=False)
    assert approved.status_code == 303, approved.text

    with client.test_session_factory() as db:
        assert db.get(Employee, employee_id).national_id == new_id, "the correction itself did not apply"
        rows = db.scalars(select(AuditLog).where(AuditLog.entity_type.in_(
            ("employee", "employee_data_change_request")))).all()
        text = " | ".join(f"{row.old_value or ''} {row.new_value or ''}" for row in rows)
    assert rows, "no audit row was written for the correction"
    assert old_id not in text and new_id not in text, text
    assert "national_id=changed" in text, text

    # The finance role reads /settings/audit: the number must not be on that page either.
    with client.test_session_factory.begin() as db:
        db.add(AdminAccount(username="audit-finance", password_hash=_hash(PASSWORD), role="finance", active=True))
    client.post("/logout", data={"csrf_token": csrf(client.get("/employees"))}, follow_redirects=False)
    page = client.get("/login")
    assert client.post("/login", data={"username": "audit-finance", "password": PASSWORD,
                                       "csrf_token": csrf(page)}, follow_redirects=False).status_code == 303
    audit = client.get("/settings/audit")
    assert audit.status_code == 200
    assert new_id not in audit.text and old_id not in audit.text

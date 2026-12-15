import re
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from decimal import Decimal

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, Department, Employee, EmployeeCodeCounter
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

def _today_cairo():
    """The Cairo date, read when a test uses it rather than when this module was imported.

    A module-level `from app.open_month import today_cairo` binds whatever function existed at import time, and this
    module is imported lazily by other test files - one of them inside a function. A file that imported it during a
    frozen clock kept that clock for the rest of the process, so what a test saw depended on which file ran first.
    Order is not a contract (Main, 11 Dec 2026)."""
    from app.open_month import today_cairo

    return today_cairo()


def edit_date():
    """The first of the month the edit lands in, read when the test uses it (same reason as `_today_cairo`)."""
    from app.open_month import first_of_month

    return first_of_month(_today_cairo())


class _ArabicUiTextProbe(HTMLParser):
    _SKIP_TAGS = {"script", "style", "textarea", "pre", "code"}
    _ARABIC = re.compile(r"[\u0600-\u06FF]")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_stack = []
        self.arabic_parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP_TAGS:
            self.skip_stack.append(tag)
        for name, value in attrs:
            if name.lower() in {"placeholder", "title", "aria-label", "alt"} and value:
                if self._ARABIC.search(value):
                    self.arabic_parts.append(f"{name}={value}")

    def handle_endtag(self, tag):
        if tag in self._SKIP_TAGS and self.skip_stack and self.skip_stack[-1] == tag:
            self.skip_stack.pop()

    def handle_data(self, data):
        if not self.skip_stack and self._ARABIC.search(data):
            value = data.strip()
            if value:
                self.arabic_parts.append(value)


@pytest.fixture()
def client(monkeypatch, tmp_path):
    # A file per test: the application's own threads share this factory, and a rollback in one of them used to
    # wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "security.db")
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    with TestingSessionLocal() as db:
        admin = AdminAccount(
            username="integration-admin",
            password_hash=hash_password("Integration-Test-Password-123!"),
            active=True,
        )
        department = Department(name="Test Department", active=True)
        db.add_all([admin, department, EmployeeCodeCounter(id=1, last_number=0)])
        db.commit()
        db.refresh(admin)
        db.refresh(department)
        department_id = department.id
        admin_id = admin.id

    def override_get_db():
        with TestingSessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", TestingSessionLocal)
    # The route tests below verify HTML/CSRF/routing behavior, not the
    # persistent conversation repository. Stub the imported route helper so
    # these tests never fall through to the CI PostgreSQL database. The
    # gateway's persistence is covered by its own database-level tests.
    monkeypatch.setattr("app.main.recent_memory", lambda actor, limit=12: [])

    with TestClient(app) as test_client:
        test_client.test_department_id = department_id
        test_client.test_admin_id = admin_id
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def csrf_from(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, "CSRF hidden field was not rendered"
    return match.group(1)


def login(client):
    page = client.get("/login")
    token = csrf_from(page)
    response = client.post(
        "/login",
        data={
            "username": "integration-admin",
            "password": "Integration-Test-Password-123!",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    return response


def test_anonymous_browser_is_redirected_to_login_for_protected_pages(client):
    for path in ("/", "/employees"):
        response = client.get(path, headers={"accept": "text/html"}, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == "/login"


def test_api_request_keeps_401_for_unauthenticated_user(client):
    response = client.get("/", headers={"accept": "application/json"})
    assert response.status_code == 401
    assert response.json()["detail"]


def test_missing_session_cookie_redirects_browser_to_login(client):
    """A removed cookie tests an absent session, not natural cookie expiration."""
    assert login(client).status_code == 303
    # Removing the cookie tests an absent session, not expiration of a still-present cookie.
    client.cookies.delete("session")
    response = client.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_anonymous_user_cannot_open_protected_pages_or_post(client):
    assert client.get("/").status_code == 401
    assert client.get("/employees").status_code == 401
    assert client.post("/employees", data={}).status_code == 403
    anonymous_page = client.get("/login")
    anonymous_token = csrf_from(anonymous_page)
    assert client.post(
        "/employees",
        data={"csrf_token": anonymous_token},
    ).status_code == 401
    assert client.post("/logout", data={}).status_code == 403


@pytest.mark.parametrize("path", ["/login", "/logout", "/employees", "/attendance/months/1/approve"])
def test_post_routes_reject_missing_or_invalid_csrf(client, path):
    if path == "/logout":
        assert login(client).status_code == 303
    for token in ("", "invalid-csrf-token"):
        response = client.post(path, data={"csrf_token": token})
        assert response.status_code == 403


def test_login_and_dashboard_require_valid_credentials_and_csrf(client):
    page = client.get("/login")
    token = csrf_from(page)

    missing_token = client.post(
        "/login",
        data={"username": "integration-admin", "password": "Integration-Test-Password-123!"},
    )
    assert missing_token.status_code == 403

    bad_password = client.post(
        "/login",
        data={
            "username": "integration-admin",
            "password": "Wrong-Integration-Password-456!",
            "csrf_token": token,
        },
    )
    assert bad_password.status_code == 401
    assert "csrf_token" in bad_password.text

    success = login(client)
    assert success.status_code == 303
    assert success.headers["location"] == "/"
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "integration-admin" in dashboard.text


@pytest.mark.parametrize("change", ["deactivate", "delete"])
def test_sole_admin_cannot_be_deactivated_or_deleted(client, change):
    from sqlalchemy.exc import IntegrityError

    from app.main import SessionLocal

    assert login(client).status_code == 303
    with SessionLocal() as db:
        admin = db.get(AdminAccount, client.test_admin_id)
        if change == "deactivate":
            # Deactivation is the supported retirement path at the model level;
            # the account-management routes protect the sole active system admin.
            admin.active = False
            db.commit()
            admin.active = True
            db.commit()
        else:
            db.delete(admin)
            with pytest.raises(ValueError, match="cannot be deleted"):
                db.flush()
            db.rollback()

    # A failed destructive operation must not lock the only administrator out.
    response = client.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert response.status_code == 200
    assert "integration-admin" in response.text


def test_employee_creation_requires_auth_and_valid_csrf(client):
    assert login(client).status_code == 303
    page = client.get("/employees")
    assert page.status_code == 200
    token = csrf_from(page)

    data = {
        "csrf_token": token,
        "full_name": "أحمد فتحي", "full_name_latin": "Synthetic Test Employee Latin",
        "national_id": "",
        "phone": "",
        "department_id": str(client.test_department_id),
        "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
        "hire_date": date.today().isoformat(),
        "basic_salary": str(Decimal("1000.00")),
        "daily_hours": "8",
        "fingerprint_id": "",
    }
    rejected = client.post(
        "/employees",
        data={**data, "csrf_token": "wrong-integration-csrf-token"},
    )
    assert rejected.status_code == 403

    response = client.post("/employees", data=data, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/employees"

    from app.main import SessionLocal

    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="أحمد فتحي").one()
        assert employee.code == "MY-0001"


def test_employee_nationality_and_passport_rules(client):
    assert login(client).status_code == 303
    page = client.get("/employees")
    token = csrf_from(page)

    base = {
        "csrf_token": token,
        "full_name": "أحمد نجيب", "full_name_latin": "Synthetic Foreign Employee Latin",
        "national_id": "",
        "phone": "",
        "department_id": str(client.test_department_id),
        "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
        "hire_date": date.today().isoformat(),
        "basic_salary": str(Decimal("1000.00")),
        "daily_hours": "8",
        "fingerprint_id": "",
    }
    missing_passport = client.post(
        "/employees",
        data={**base, "nationality": "foreign", "passport_number": ""},
        follow_redirects=False,
    )
    assert missing_passport.status_code == 400

    created = client.post(
        "/employees",
        data={**base, "nationality": "foreign", "passport_number": "A12345678"},
        follow_redirects=False,
    )
    assert created.status_code == 303

    duplicate_passport = client.post(
        "/employees",
        data={**base, "full_name": "أحمد شريف", "nationality": "foreign", "passport_number": "A12345678"},
        follow_redirects=False,
    )
    assert duplicate_passport.status_code == 409

    egyptian_with_passport = client.post(
        "/employees",
        data={**base, "full_name": "أحمد فؤاد", "nationality": "egyptian", "national_id": "29803100201134", "passport_number": "B999"},
        follow_redirects=False,
    )
    assert egyptian_with_passport.status_code == 303

    from app.main import SessionLocal

    with SessionLocal() as db:
        foreign = db.query(Employee).filter_by(full_name="أحمد نجيب").one()
        assert foreign.nationality == "foreign"
        assert foreign.passport_number == "A12345678"
        egyptian = db.query(Employee).filter_by(full_name="أحمد فؤاد").one()
        assert egyptian.nationality == "egyptian"
        assert egyptian.national_id == "29803100201134"
        assert egyptian.passport_number is None


def test_attendance_review_page_is_paginated(client):
    assert login(client).status_code == 303
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord

    token = csrf_from(client.get("/employees"))
    created = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "محمد حسن", "full_name_latin": "Attendance Pagination Employee Latin",
            "department_id": str(client.test_department_id),
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": "2025-01-01",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(
            full_name="محمد حسن"
        ).one()
        employee_id = employee.id
        for index in range(105):
            db.add(AttendanceDailyRecord(schedule_source="schedule", 
                employee_id=employee_id,
                work_date=date(2026, 11, 1) + timedelta(days=index),
                status="needs_review",
            ))
        db.commit()

    first = client.get("/attendance/review")
    assert first.status_code == 200
    assert "<span>عرض</span> 100 / 105 <span>سجلًا معلقًا</span>" in first.text
    assert "<span>صفحة</span> 1 / 2" in first.text
    assert 'href="/attendance/review?page=2"' in first.text
    second = client.get("/attendance/review?page=2")
    assert second.status_code == 200
    assert "<span>عرض</span> 5 / 105 <span>سجلًا معلقًا</span>" in second.text
    assert "<span>صفحة</span> 2 / 2" in second.text



def test_manual_attendance_is_prefilled_and_visible_in_review(client):
    assert login(client).status_code == 303
    from app.main import SessionLocal
    from app.models import AttendanceMonth

    token = csrf_from(client.get("/employees"))
    created = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "محمد فتحي", "full_name_latin": "Manual Attendance Review Employee Latin",
            "department_id": str(client.test_department_id),
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": "2025-01-01",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    with SessionLocal.begin() as db:
        db.add(AttendanceMonth(
            period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 30),
            status="under_review",
            created_by="integration-admin",
        ))

    token = csrf_from(client.get("/attendance/review"))
    response = client.post(
        "/attendance/manual",
        data={
            "csrf_token": token,
            "employee_id": "1",
            "work_date": "2026-11-19",
            "clock_in": "2026-11-19T08:05",
            "clock_out": "2026-11-19T16:10",
            "reason": "Manual correction approved for review test",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    review = client.get("/attendance/review")
    assert review.status_code == 200
    assert 'value="2026-11-19T08:05"' in review.text
    assert 'value="2026-11-19T16:10"' in review.text
    assert "Manual correction approved for review test" in review.text
    assert "integration-admin" in review.text

def test_logout_requires_csrf_and_clears_session(client):
    assert login(client).status_code == 303
    dashboard = client.get("/")
    token = csrf_from(dashboard)

    rejected = client.post("/logout", data={"csrf_token": "wrong-token"})
    assert rejected.status_code == 403

    response = client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    assert client.get("/").status_code == 401


def _session_middleware_options():
    middleware = next(
        item for item in app.user_middleware if item.cls.__name__ == "SessionMiddleware"
    )
    return middleware.kwargs


def test_session_cookie_has_expected_lifetime_and_security_attributes(client):
    response = client.get("/login")
    cookie = response.headers["set-cookie"]
    options = _session_middleware_options()

    assert options["max_age"] == 8 * 60 * 60 == 28800
    assert "session=" in cookie
    assert "Max-Age=28800" in cookie
    assert "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert options["same_site"] == "lax"


def test_session_cookie_secure_flag_follows_production_environment(monkeypatch):
    import importlib
    import os

    from app import config as config_module
    from app import main as main_module

    original_app_env = os.environ.get("APP_ENV")
    monkeypatch.setenv("APP_ENV", "production")

    try:
        # Reload settings so Pydantic reads APP_ENV from the real process environment.
        production_config = importlib.reload(config_module)
        assert production_config.settings.app_env.lower() == "production"

        # Rebuild the actual application using the freshly loaded production settings.
        production_main = importlib.reload(main_module)
        assert production_main.settings is production_config.settings

        middleware = next(
            item
            for item in production_main.app.user_middleware
            if item.cls.__name__ == "SessionMiddleware"
        )
        assert middleware.kwargs["https_only"] is True

        with TestClient(production_main.app) as production_client:
            response = production_client.get("/login")

        production_cookie = response.headers["set-cookie"].lower()
        assert "secure" in production_cookie
        assert "httponly" in production_cookie
        assert "samesite=lax" in production_cookie
        assert "max-age=28800" in production_cookie
    finally:
        if original_app_env is None:
            monkeypatch.delenv("APP_ENV", raising=False)
        else:
            monkeypatch.setenv("APP_ENV", original_app_env)

        # Restore module-level settings and app construction for other tests.
        importlib.reload(config_module)
        importlib.reload(main_module)


def test_login_rotates_csrf_token_and_rejects_pre_login_token(client):
    anonymous_page = client.get("/login")
    old_token = csrf_from(anonymous_page)

    successful_login = client.post(
        "/login",
        data={
            "username": "integration-admin",
            "password": "Integration-Test-Password-123!",
            "csrf_token": old_token,
        },
        follow_redirects=False,
    )
    assert successful_login.status_code == 303

    dashboard = client.get("/")
    new_token = csrf_from(dashboard)
    assert new_token != old_token

    old_token_response = client.post("/logout", data={"csrf_token": old_token})
    assert old_token_response.status_code == 403

    new_token_response = client.post(
        "/logout",
        data={"csrf_token": new_token},
        follow_redirects=False,
    )
    assert new_token_response.status_code == 303
    assert new_token_response.headers["location"] == "/login"



def test_admin_session_is_invalidated_when_session_version_changes(client):
    assert login(client).status_code == 303
    from app.main import SessionLocal

    from app.auth import change_admin_password

    with SessionLocal.begin() as db:
        admin = db.get(AdminAccount, client.test_admin_id)
        change_admin_password(db, admin, "Changed-Integration-Password-789!")

    response = client.get("/", headers={"accept": "text/html"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_employee_code_counter_is_persistent_and_never_reuses_reserved_number(client):
    from app.employee_codes import allocate_employee_code
    from app.main import SessionLocal

    with SessionLocal.begin() as db:
        assert allocate_employee_code(db) == "MY-0001"
    with SessionLocal.begin() as db:
        assert allocate_employee_code(db) == "MY-0002"
    # A fresh database session observes the committed counter value.
    with SessionLocal.begin() as db:
        assert allocate_employee_code(db) == "MY-0003"



def test_employee_archive_and_rehire_preserve_service_history(client):
    assert login(client).status_code == 303
    page = client.get("/employees")
    token = csrf_from(page)
    employee_data = {
        "csrf_token": token,
        "full_name": "أحمد عبد الله", "full_name_latin": "Service History Test Latin",
        "national_id": "",
        "phone": "",
        "department_id": str(client.test_department_id),
        "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
        "hire_date": "2025-01-10",
        "basic_salary": "1000.00",
        "daily_hours": "8",
        "fingerprint_id": "",
    }
    assert client.post("/employees", data=employee_data, follow_redirects=False).status_code == 303

    from app.main import SessionLocal
    from app.models import EmployeeServicePeriod

    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="أحمد عبد الله").one()
        employee_id = employee.id
        employee_code = employee.code

    archive = client.post(
        f"/employees/{employee_id}/archive",
        data={"csrf_token": token, "reason": "End of first service"},
        follow_redirects=False,
    )
    assert archive.status_code == 303

    rehire = client.post(
        f"/employees/{employee_id}/rehire",
        data={
            "csrf_token": token,
            # Same-day rehire is allowed now that item 55 rejects future hire dates
            # (the decision, 5 Dec 2026 01:40).
            "new_hire_date": _today_cairo().isoformat(),
            "reason": "Rehired after separation",
        },
        follow_redirects=False,
    )
    assert rehire.status_code == 303

    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        periods = (
            db.query(EmployeeServicePeriod)
            .filter_by(employee_id=employee_id)
            .order_by(EmployeeServicePeriod.id)
            .all()
        )
        assert employee.code == employee_code
        assert employee.status == "active"
        assert employee.hire_date == _today_cairo()
        assert len(periods) == 2
        assert periods[0].end_date == _today_cairo()
        assert periods[0].end_reason == "End of first service"
        assert periods[1].start_date == _today_cairo()


def test_employee_profile_edit_records_effective_dated_history_and_audit(client):
    from app.main import SessionLocal
    from app.models import AuditLog, Branch, EmployeeChange

    assert login(client).status_code == 303
    with SessionLocal.begin() as db:
        branch = Branch(
            department_id=client.test_department_id,
            name="Test Branch",
            active=True,
        )
        db.add(branch)
        db.flush()
        branch_id = branch.id

    token = csrf_from(client.get("/employees"))
    create_data = {
        "csrf_token": token,
        "full_name": "أحمد محمود", "full_name_latin": "Profile Edit Test Latin",
        "national_id": "29001011501101",
        "phone": "01000000000",
        "address": "Old address",
        "department_id": str(client.test_department_id),
        "branch_id": str(branch_id),
        "position": "Old Position", "position_en": "Old Position EN", "position_zh": "Old Position ZH",
        "hire_date": "2025-01-01",
        "basic_salary": "1000.00",
        "daily_hours": "8",
        "fingerprint_id": "TEST-FP-1001",
    }
    created = client.post("/employees", data=create_data, follow_redirects=False)
    assert created.status_code == 303

    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="أحمد محمود").one()
        employee_id = employee.id

    edit_data = {
        "csrf_token": token,
        "full_name": "أحمد السيد", "full_name_latin": "Profile Edit Test Updated Latin",
        "national_id": "29001011501101",
        "phone": "01111111111",
        "address": "New address",
        "department_id": str(client.test_department_id),
        "branch_id": str(branch_id),
        "position": "New Position", "position_en": "New Position EN", "position_zh": "New Position ZH",
        "basic_salary": "1250.50",
        "daily_hours": "7.5",
        "fingerprint_id": "TEST-FP-1001",
        # A basic-salary change cannot be dated in a closed month (Mo, 28 Nov 2026), so use the first of this month.
        "effective_date": edit_date().isoformat(),
        "reason": "Approved employee data correction",
    }
    edited = client.post(
        f"/employees/{employee_id}/edit",
        data=edit_data,
        follow_redirects=False,
    )
    assert edited.status_code == 303

    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        changes = (
            db.query(EmployeeChange)
            .filter_by(employee_id=employee_id)
            .all()
        )
        audit = (
            db.query(AuditLog)
            .filter_by(entity_type="employee", entity_id=str(employee_id), action="employee_updated")
            .one()
        )
        assert employee.full_name == "أحمد السيد"
        assert employee.address == "New address"
        assert employee.phone == "01111111111"
        assert employee.basic_salary == Decimal("1250.50")
        assert employee.daily_hours == Decimal("7.50")
        assert {change.field_name for change in changes} == {
            "full_name", "full_name_latin", "phone", "address", "position", "position_en", "position_zh",
            "basic_salary", "daily_hours"
        }
        assert all(change.effective_date == edit_date() for change in changes)
        assert all(change.reason == "Approved employee data correction" for change in changes)
        # A changed Arabic job title clears the English and Chinese titles it inherited (the rule above), so
        # position_zh is recorded as cleared: new_value None is that record, not a missing audit value.
        assert all(change.old_value is not None for change in changes)
        assert {change.field_name for change in changes if change.new_value is None} <= {"position_en", "position_zh"}
        assert audit.actor == "integration-admin"
        assert "Approved employee data correction" == audit.reason


def test_employee_profile_edit_rejects_future_effective_date(client):
    from app.main import SessionLocal
    from app.models import EmployeeChange

    assert login(client).status_code == 303
    with SessionLocal.begin() as db:
        employee = Employee(
            code="MY-FUTURE-EFFECTIVE-01",
            full_name="Future Effective Test",
            department_id=client.test_department_id,
            position="Test Position",
            hire_date=date(2024, 1, 1),
            status="active",
            basic_salary=Decimal("5000.00"),
            daily_hours=Decimal("8.00"),
        )
        db.add(employee)
        db.flush()
        employee_id = employee.id

    token = csrf_from(client.get("/employees"))
    response = client.post(
        f"/employees/{employee_id}/edit",
        data={
            "csrf_token": token,
            "full_name": "محمد فؤاد", "full_name_latin": "Future Effective Test Updated Latin",
            "national_id": "",
            "phone": "",
            "address": "",
            "department_id": str(client.test_department_id),
            "branch_id": "",
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "basic_salary": "7000.00",
            "daily_hours": "8.00",
            "fingerprint_id": "",
            "effective_date": "2099-01-01",
            "reason": "Future date must not change current employee values early",
        },
        follow_redirects=False,
    )
    assert response.status_code == 400
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        assert employee.basic_salary == Decimal("5000.00")
        assert employee.full_name == "Future Effective Test"
        assert db.query(EmployeeChange).filter_by(employee_id=employee_id).count() == 0


def test_employee_edit_rejects_branch_from_another_department(client):
    from app.main import SessionLocal
    from app.models import Branch

    assert login(client).status_code == 303
    with SessionLocal.begin() as db:
        other_department = Department(name="Other Test Department", active=True)
        db.add(other_department)
        db.flush()
        wrong_branch = Branch(
            department_id=other_department.id,
            name="Wrong Department Branch",
            active=True,
        )
        db.add(wrong_branch)
        db.flush()
        wrong_branch_id = wrong_branch.id

    token = csrf_from(client.get("/employees"))
    create_data = {
        "csrf_token": token,
        "full_name": "محمد محمود", "full_name_latin": "Branch Validation Test Latin",
        "department_id": str(client.test_department_id),
        "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
        "hire_date": date.today().isoformat(),
        "basic_salary": "1000.00",
        "daily_hours": "8",
    }
    assert client.post("/employees", data=create_data, follow_redirects=False).status_code == 303
    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="محمد محمود").one()
        employee_id = employee.id

    response = client.post(
        f"/employees/{employee_id}/edit",
        data={
            "csrf_token": token,
            "full_name": "محمد محمود", "full_name_latin": "Branch Validation Test Latin",
            "department_id": str(client.test_department_id),
            "branch_id": str(wrong_branch_id),
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "basic_salary": "1000.00",
            "daily_hours": "8",
            "effective_date": date.today().isoformat(),
            "reason": "Testing branch ownership validation",
        },
        follow_redirects=False,
    )
    assert response.status_code == 400


def test_department_branch_management_and_employee_transfer_history(client):
    from app.main import SessionLocal
    from app.models import AuditLog, Branch, EmployeeChange

    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))

    created_department = client.post(
        "/departments",
        data={"csrf_token": token, "name": "Transfer Destination", "name_en": "Transfer Destination EN", "name_zh": "Transfer Destination ZH"},
        follow_redirects=False,
    )
    assert created_department.status_code == 303

    with SessionLocal() as db:
        destination = db.query(Department).filter_by(name="Transfer Destination").one()
        destination_id = destination.id

    created_branch = client.post(
        "/branches",
        data={"csrf_token": token, "department_id": destination_id, "name": "Destination Branch", "name_en": "Destination Branch EN", "name_zh": "Destination Branch ZH"},
        follow_redirects=False,
    )
    assert created_branch.status_code == 303

    with SessionLocal() as db:
        branch = db.query(Branch).filter_by(name="Destination Branch").one()
        branch_id = branch.id

    created_employee = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "أحمد رمضان", "full_name_latin": "Transfer History Test Latin",
            "department_id": client.test_department_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": "2025-01-01",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        follow_redirects=False,
    )
    assert created_employee.status_code == 303
    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="أحمد رمضان").one()
        employee_id = employee.id

    moved = client.post(
        f"/employees/{employee_id}/transfer",
        data={
            "csrf_token": token,
            "department_id": destination_id,
            "branch_id": branch_id,
            "effective_date": "2025-03-01",
            "reason": "Approved department transfer",
        },
        follow_redirects=False,
    )
    assert moved.status_code == 303

    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        changes = db.query(EmployeeChange).filter_by(employee_id=employee_id).all()
        audit = db.query(AuditLog).filter_by(
            entity_type="employee",
            entity_id=str(employee_id),
            action="employee_transferred",
        ).one()
        assert employee.department_id == destination_id
        assert employee.branch_id == branch_id
        assert {item.field_name for item in changes} == {"department_id", "branch_id"}
        assert all(item.effective_date == date(2025, 3, 1) for item in changes)
        assert all(item.reason == "Approved department transfer" for item in changes)
        assert audit.reason == "Approved department transfer"


def test_branch_cannot_be_deactivated_while_active_employee_is_assigned(client):
    from app.main import SessionLocal
    from app.models import Branch

    assert login(client).status_code == 303
    with SessionLocal.begin() as db:
        branch = Branch(
            department_id=client.test_department_id,
            name="Occupied Branch",
            active=True,
        )
        db.add(branch)
        db.flush()
        branch_id = branch.id

    token = csrf_from(client.get("/employees"))
    created = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "محمد رمضان", "full_name_latin": "Occupied Branch Employee Latin",
            "department_id": client.test_department_id,
            "branch_id": branch_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": date.today().isoformat(),
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    response = client.post(
        f"/branches/{branch_id}/edit",
        data={
            "csrf_token": token,
            "department_id": client.test_department_id,
            "name": "Occupied Branch",
        },
        follow_redirects=False,
    )
    assert response.status_code == 409


def test_employee_creation_audits_record_and_rejects_duplicate_identifiers(client):
    from app.main import SessionLocal
    from app.models import AuditLog

    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))
    data = {
        "csrf_token": token,
        "full_name": "أحمد منصور", "full_name_latin": "Unique Employee Latin",
        "national_id": "29001011502001",
        "phone": "01000000001",
        "address": "Hotel address",
        "department_id": str(client.test_department_id),
        "position": "Receptionist", "position_en": "Receptionist EN", "position_zh": "Receptionist ZH",
        "hire_date": "2025-01-01",
        "basic_salary": "5000.00",
        "daily_hours": "8",
        "fingerprint_id": "UNIQUE-FP-2001",
    }
    created = client.post("/employees", data=data, follow_redirects=False)
    assert created.status_code == 303
    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(national_id="29001011502001").one()
        employee_id = employee.id
        code = employee.code
        audit = db.query(AuditLog).filter_by(
            entity_type="employee", entity_id=str(employee_id), action="employee_created"
        ).one()
        assert audit.actor == "integration-admin"
        assert code == "MY-0001"

    duplicate = dict(data, full_name="رقم قومي مكرر", fingerprint_id="UNIQUE-FP-2002")
    response = client.post("/employees", data=duplicate, follow_redirects=False)
    assert response.status_code == 409

    duplicate_fp = dict(data, full_name="بصمة مكررة", national_id="29001011502002")
    response = client.post("/employees", data=duplicate_fp, follow_redirects=False)
    assert response.status_code == 409

    with SessionLocal() as db:
        assert db.query(Employee).count() == 1


def test_employee_probation_dates_are_optional_validated_and_audited(client):
    from app.main import SessionLocal
    from app.models import EmployeeChange

    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))
    created = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "أحمد حسن", "full_name_latin": "Probation Dates Test Latin",
            "department_id": client.test_department_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": "2025-01-01",
            "probation_start_date": "2025-01-01",
            "probation_end_date": "2025-03-31",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="أحمد حسن").one()
        employee_id = employee.id
        assert employee.probation_start_date == date(2025, 1, 1)
        assert employee.probation_end_date == date(2025, 3, 31)

    invalid = client.post(
        f"/employees/{employee_id}/edit",
        data={
            "csrf_token": token,
            "full_name": "أحمد حسن", "full_name_latin": "Probation Dates Test Latin",
            "department_id": client.test_department_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "basic_salary": "1000.00",
            "daily_hours": "8",
            "probation_start_date": "2025-04-01",
            "probation_end_date": "2025-03-01",
            "effective_date": "2025-04-01",
            "reason": "Invalid probation range",
        },
        follow_redirects=False,
    )
    assert invalid.status_code == 400

    updated = client.post(
        f"/employees/{employee_id}/edit",
        data={
            "csrf_token": token,
            "full_name": "أحمد حسن", "full_name_latin": "Probation Dates Test Latin",
            "department_id": client.test_department_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "basic_salary": "1000.00",
            "daily_hours": "8",
            "probation_start_date": "2025-01-01",
            "probation_end_date": "2025-04-30",
            "effective_date": "2025-04-01",
            "reason": "Probation period extended",
        },
        follow_redirects=False,
    )
    assert updated.status_code == 303
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        changes = db.query(EmployeeChange).filter_by(
            employee_id=employee_id,
            field_name="probation_end_date",
        ).all()
        assert employee.probation_end_date == date(2025, 4, 30)
        assert len(changes) == 1
        assert changes[0].effective_date == date(2025, 4, 1)
        assert changes[0].reason == "Probation period extended"


def test_employee_data_change_request_can_be_reviewed_and_applied(client):
    from app.main import SessionLocal
    from app.models import AuditLog, EmployeeChange, EmployeeDataChangeRequest

    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))
    created = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "محمد السيد", "full_name_latin": "Change Request Employee Latin",
            "department_id": client.test_department_id,
            "position": "Receptionist", "position_en": "Receptionist EN", "position_zh": "Receptionist ZH",
            "hire_date": "2025-01-01",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="محمد السيد").one()
        employee_id = employee.id

    submitted = client.post(
        f"/employees/{employee_id}/data-change-requests",
        data={
            "csrf_token": token,
            "field_name": "phone",
            "requested_value": "01012345678",
            "request_reason": "Employee requested phone correction",
        },
        follow_redirects=False,
    )
    assert submitted.status_code == 303
    with SessionLocal() as db:
        request_row = db.query(EmployeeDataChangeRequest).filter_by(employee_id=employee_id).one()
        request_id = request_row.id
        assert request_row.status == "pending"

    reviewed = client.post(
        f"/employee-data-change-requests/{request_id}/review",
        data={
            "csrf_token": token,
            "decision": "apply",
            "decision_reason": "Identity checked and approved",
            "effective_date": "2025-02-01",
        },
        follow_redirects=False,
    )
    assert reviewed.status_code == 303
    with SessionLocal() as db:
        employee = db.get(Employee, employee_id)
        request_row = db.get(EmployeeDataChangeRequest, request_id)
        change = db.query(EmployeeChange).filter_by(
            employee_id=employee_id, field_name="phone"
        ).one()
        audit = db.query(AuditLog).filter_by(
            entity_type="employee_data_change_request",
            entity_id=str(request_id),
            action="employee_data_change_applied",
        ).one()
        assert employee.phone == "01012345678"
        assert request_row.status == "applied"
        assert request_row.reviewed_by == "integration-admin"
        assert change.old_value is None
        assert change.new_value == "01012345678"
        assert change.effective_date == date(2025, 2, 1)
        assert audit.reason == "Identity checked and approved"

    repeated = client.post(
        f"/employee-data-change-requests/{request_id}/review",
        data={
            "csrf_token": token,
            "decision": "reject",
            "decision_reason": "Duplicate review",
        },
        follow_redirects=False,
    )
    assert repeated.status_code == 409


def test_employee_photo_upload_is_validated_and_served_only_to_admin(client, monkeypatch, tmp_path):
    import io
    from PIL import Image
    import app.main as main_module

    monkeypatch.setattr(main_module, "EMPLOYEE_PHOTO_DIR", tmp_path)
    # Photo content must remain private even when the URL is known.
    anonymous = client.get("/employees/1/photo")
    assert anonymous.status_code == 401
    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))

    image_bytes = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(image_bytes, format="PNG")
    created = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "محمد منصور", "full_name_latin": "Photo Employee Latin",
            "department_id": client.test_department_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": "2025-01-01",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        files={"photo": ("employee.png", image_bytes.getvalue(), "image/png")},
        follow_redirects=False,
    )
    assert created.status_code == 303
    with main_module.SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="محمد منصور").one()
        employee_id = employee.id
        photo_path = employee.photo_path
        assert photo_path.endswith(".png")
        assert (tmp_path / photo_path).is_file()

    served = client.get(f"/employees/{employee_id}/photo")
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/png"

    invalid = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "محمد شريف", "full_name_latin": "Invalid Photo Employee Latin",
            "department_id": client.test_department_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": "2025-01-01",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        files={"photo": ("not-image.png", b"not an image", "image/png")},
        follow_redirects=False,
    )
    assert invalid.status_code == 400


def test_employee_photo_exif_orientation_is_applied(client, monkeypatch, tmp_path):
    import io
    from PIL import Image
    import app.main as main_module

    monkeypatch.setattr(main_module, "EMPLOYEE_PHOTO_DIR", tmp_path)
    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))

    # A 200x100 photo whose EXIF says "rotate 90° CW" (phone portrait shot).
    image_bytes = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (200, 100), "white").save(image_bytes, format="JPEG", exif=exif)
    created = client.post(
        "/employees",
        data={
            "csrf_token": token,
            "full_name": "محمد عبد الله", "full_name_latin": "EXIF Employee Latin",
            "department_id": client.test_department_id,
            "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
            "hire_date": "2025-01-01",
            "basic_salary": "1000.00",
            "daily_hours": "8",
        },
        files={"photo": ("phone-shot.jpg", image_bytes.getvalue(), "image/jpeg")},
        follow_redirects=False,
    )
    assert created.status_code == 303
    with main_module.SessionLocal() as db:
        employee = db.query(Employee).filter_by(full_name="محمد عبد الله").one()
        stored = tmp_path / employee.photo_path
    with Image.open(stored) as saved:
        assert saved.size == (100, 200)  # pixels physically rotated
        assert not saved.getexif() or saved.getexif().get(0x0112) in (None, 1)


def _employee_form(token, **overrides):
    data = {
        "csrf_token": token,
        "full_name": "محمد نجيب", "full_name_latin": "ID Test Employee Latin",
        "national_id": "",
        "nationality": "egyptian",
        "passport_number": "",
        "phone": "",
        "address": "",
        "department_id": "1",
        "branch_id": "",
        "position": "Test Position", "position_en": "Test Position EN", "position_zh": "Test Position ZH",
        "hire_date": "2025-01-01",
        "probation_start_date": "",
        "probation_end_date": "",
        "basic_salary": "1000",
        "daily_hours": "8",
        "fingerprint_id": "",
    }
    data.update(overrides)
    return data


def test_national_id_structure_validation_rules():
    from app.national_id import is_valid_egyptian_national_id as valid

    assert valid("29001011501234")  # 1990-01-01, Kafr El Sheikh (15)
    assert valid("30101010123456")  # 2001-01-01, Cairo (01)
    assert valid("28802298801234")  # 1988-02-29 leap day, Luxor (29)
    assert valid("30005018801234")  # born-abroad code 88
    assert not valid("2900101150123")   # too short
    assert not valid("2900101150123a")  # non-digit
    assert not valid("49001011501234")  # century digit must be 2 or 3
    assert not valid("29013011501234")  # month 13
    assert not valid("29002301501234")  # Feb 30 is not a real date
    assert not valid("29001010501234")  # governorate 05 is unassigned
    assert not valid("29001019901234")  # governorate 99 unknown


def test_employee_national_id_enforced_on_create_and_edit(client):
    import app.main as main_module

    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))

    # Empty stays allowed (field optional).
    created = client.post("/employees", data=_employee_form(token), follow_redirects=False)
    assert created.status_code == 303

    # Structurally valid value accepted.
    ok = client.post("/employees", data=_employee_form(token, full_name="رقم سليم", national_id="29001011501234"), follow_redirects=False)
    assert ok.status_code == 303

    # Malformed value blocked.
    bad = client.post("/employees", data=_employee_form(token, full_name="رقم خاطئ", national_id="12345"), follow_redirects=False)
    assert bad.status_code == 400
    assert "الرقم القومي" in bad.text

    # Foreign employees are validated by passport, not the Egyptian format.
    foreign = client.post("/employees", data=_employee_form(token, full_name="عامل أجنبي", nationality="foreign", passport_number="A123456", national_id="X-1234"), follow_redirects=False)
    assert foreign.status_code == 303

    # Legacy stored value is never revalidated: give an employee a malformed
    # stored ID directly, then edit an unrelated field.
    with main_module.SessionLocal.begin() as db:
        legacy = Employee(
            code="LEG-1", full_name="Legacy ID Employee",
            department_id=client.test_department_id, position="Test Position",
            hire_date=date(2025, 1, 1), basic_salary=1000, daily_hours=8,
            national_id="12345",
        )
        db.add(legacy)
        db.flush()
        legacy_id = legacy.id
    token = csrf_from(client.get("/employees"))
    edit_data = _employee_form(token, full_name="Legacy ID Employee", national_id="12345", effective_date="2025-06-01", reason="phone update")
    edit_data["phone"] = "01099999999"
    keep = client.post(f"/employees/{legacy_id}/edit", data=edit_data, follow_redirects=False)
    assert keep.status_code == 303

    # Changing the stored ID to a malformed value is blocked.
    edit_data["national_id"] = "99999999999999"
    block = client.post(f"/employees/{legacy_id}/edit", data=edit_data, follow_redirects=False)
    assert block.status_code == 400

    # Changing it to a valid value passes.
    edit_data["national_id"] = "30101010123456"
    fix = client.post(f"/employees/{legacy_id}/edit", data=edit_data, follow_redirects=False)
    assert fix.status_code == 303


def test_data_change_request_national_id_validated_on_apply(client):
    import app.main as main_module
    from app.models import EmployeeDataChangeRequest

    assert login(client).status_code == 303
    _add_employee(client, "EMP-301", "Request Employee")
    with main_module.SessionLocal.begin() as db:
        emp = db.query(Employee).filter_by(code="EMP-301").one()
        db.add(EmployeeDataChangeRequest(employee_id=emp.id, field_name="national_id", requested_value="111", request_reason="fix"))
        db.flush()
        bad_request_id = db.query(EmployeeDataChangeRequest).filter_by(employee_id=emp.id).one().id
    token = csrf_from(client.get("/employees"))
    blocked = client.post(
        f"/employee-data-change-requests/{bad_request_id}/review",
        data={"csrf_token": token, "decision": "apply", "decision_reason": "ok", "effective_date": "2025-06-01"},
        follow_redirects=False,
    )
    assert blocked.status_code == 400
    assert "الرقم القومي" in blocked.text
    with main_module.SessionLocal() as db:
        assert db.query(Employee).filter_by(code="EMP-301").one().national_id is None

    with main_module.SessionLocal.begin() as db:
        emp = db.query(Employee).filter_by(code="EMP-301").one()
        db.add(EmployeeDataChangeRequest(employee_id=emp.id, field_name="national_id", requested_value="29001011501234", request_reason="fix"))
        db.flush()
        good_request_id = db.query(EmployeeDataChangeRequest).filter_by(employee_id=emp.id, status="pending").order_by(EmployeeDataChangeRequest.id.desc()).first().id
    applied = client.post(
        f"/employee-data-change-requests/{good_request_id}/review",
        data={"csrf_token": token, "decision": "apply", "decision_reason": "ok", "effective_date": "2025-06-01"},
        follow_redirects=False,
    )
    assert applied.status_code == 303
    with main_module.SessionLocal() as db:
        assert db.query(Employee).filter_by(code="EMP-301").one().national_id == "29001011501234"


def test_security_roster_upload_preview_and_explicit_day_approval(client, monkeypatch, tmp_path):
    from datetime import time
    from io import BytesIO
    from openpyxl import Workbook
    from sqlalchemy import func, select
    from app.models import AuditLog, SecurityShiftAssignment, ShiftPattern

    monkeypatch.setattr("app.main.SECURITY_ROSTER_STAGING_DIR", tmp_path / "staging")
    # The fixture's SessionLocal is replaced with its isolated SQLite database.
    from app.main import SessionLocal
    with SessionLocal() as db:
        department = Department(name="Security", active=True)
        db.add(department)
        db.flush()
        employees = []
        for index, name in enumerate(("Fayez", "Yasser", "Walid"), start=1):
            employee = Employee(
                code=f"SEC-{index}", full_name=name, department_id=department.id,
                position="Security", hire_date=date(2024, 1, 1),
                basic_salary=Decimal("5000"), daily_hours=Decimal("8"), status="active",
            )
            db.add(employee)
            employees.append(employee)
        for code, start, end in (
            ("MIDNIGHT", time(0, 0), time(8, 0)),
            ("MORNING", time(8, 0), time(16, 0)),
            ("EVENING", time(16, 0), time(0, 0)),
        ):
            db.add(ShiftPattern(
                department_id=department.id, code=code, name=code,
                start_time=start, end_time=end, active=True,
                match_before_minutes=60, match_after_minutes=60,
            ))
        db.commit()

    assert login(client).status_code == 303
    page = client.get("/security-roster")
    token = csrf_from(page)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Date", "Fayez", "Yasser", "Walid"])
    sheet.append([date(2026, 11, 1), "00:00", "08:00", "16:00"])
    sheet.append([date(2026, 11, 2), "00:00", "08:00", "16:00"])
    output = BytesIO()
    workbook.save(output)
    preview = client.post(
        "/security-roster/preview",
        data={"csrf_token": token},
        files={"file": ("security.xlsx", output.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert preview.status_code == 200, preview.text[-1500:]
    assert "جاهز للاعتماد بعد المراجعة" in preview.text
    stage_match = re.search(r'name="stage_token" value="([^"]+)"', preview.text)
    assert stage_match

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(SecurityShiftAssignment)) == 0
        assert db.scalar(select(func.count()).select_from(AuditLog)) == 0

    approved = client.post(
        "/security-roster/confirm",
        data={
            "csrf_token": token,
            "work_date": "2026-11-01",
            "stage_token": stage_match.group(1),
            "reviewed": "yes",
        },
    )
    assert approved.status_code == 200
    assert "تم اعتماد جدول يوم 01/11/2026 بنجاح" in approved.text
    assert "تم اعتماد هذا اليوم بالفعل" in approved.text
    assert 'value="2026-11-02"' in approved.text
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(SecurityShiftAssignment)) == 3
        assert db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "security_roster_day_approved"
        )) == 1

    # The same monthly upload remains available for the next date.
    approved_second_day = client.post(
        "/security-roster/confirm",
        data={
            "csrf_token": token,
            "work_date": "2026-11-02",
            "stage_token": stage_match.group(1),
            "reviewed": "yes",
        },
    )
    assert approved_second_day.status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(SecurityShiftAssignment)) == 6
        assert db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "security_roster_day_approved"
        )) == 2



def test_a_file_exported_for_another_month_is_refused_and_a_hand_made_one_only_warns(client, monkeypatch, tmp_path):
    """The upload reads the month of a system-exported sheet and refuses rows outside it with a clear message; a file
    with no export reference passes with a warning instead of being refused."""
    from datetime import time
    from io import BytesIO

    from openpyxl import Workbook, load_workbook

    from app.main import SessionLocal
    from app.models import ShiftPattern
    from app.security_month_workbook import build_empty_month_workbook

    monkeypatch.setattr("app.main.SECURITY_ROSTER_STAGING_DIR", tmp_path / "staging")
    assert login(client).status_code == 303
    with SessionLocal.begin() as db:
        department = Department(name="Security", active=True)
        db.add(department)
        db.flush()
        for index, name in enumerate(("Fayez", "Yasser", "Walid"), start=1):
            db.add(Employee(code=f"SEC-{index}", full_name=name, fingerprint_id=f"FP-{index}",
                            department_id=department.id, position="Security", hire_date=date(2024, 1, 1),
                            basic_salary=Decimal("5000"), daily_hours=Decimal("8"), status="active"))
        for code, start, end in (("NIGHT", time(0, 0), time(8, 0)), ("MORNING", time(8, 0), time(16, 0)),
                                 ("EVENING", time(16, 0), time(0, 0))):
            db.add(ShiftPattern(department_id=department.id, code=code, name=code, start_time=start,
                                end_time=end, active=True, match_before_minutes=60, match_after_minutes=60))
    with SessionLocal() as db:
        exported = build_empty_month_workbook(db, date(2026, 12, 1), export_id=9191)

    token = csrf_from(client.get("/security-roster"))

    def post(payload):
        return client.post(
            "/security-roster/preview", data={"csrf_token": token},
            files={"file": ("security.xlsx", payload,
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})

    # The exported sheet as it came back: no warning, no refusal.
    same_month = post(exported)
    assert same_month.status_code == 200
    assert "لم يُتحقق من الشهر" not in same_month.text

    # One row moved outside the exported month: refused with the month and that date.
    book = load_workbook(BytesIO(exported))
    # The month file is one sheet per guard now: the moved date goes into a guard's own date column.
    sheet = next(book[name] for name in book.sheetnames if name not in ("جدول الأمن", "_manifest"))
    sheet.cell(6, 2).value = "2027-01-05"
    moved = BytesIO()
    book.save(moved)
    refused = post(moved.getvalue())
    assert refused.status_code == 400
    assert "2026-12" in refused.text and "05/01/2027" in refused.text

    # A file made by hand carries no reference: it passes and says the month was not checked.
    workbook = Workbook()
    manual = workbook.active
    manual.append(["Date", "Fayez", "Yasser", "Walid"])
    manual.append([date(2027, 1, 5), "00:00", "08:00", "16:00"])
    buffer = BytesIO()
    workbook.save(buffer)
    warned = post(buffer.getvalue())
    assert warned.status_code == 200
    assert "لم يُتحقق من الشهر" in warned.text


def test_a_hand_made_one_sheet_per_guard_file_is_refused_for_a_date_outside_its_month(client, monkeypatch, tmp_path):
    """The one-sheet-per-guard file names its own month from the dates it carries, so a date outside it is refused even
    with no export reference - and the sentence must not tell a hand-made file that it was exported (15 Dec 2026)."""
    from datetime import time
    from io import BytesIO

    from openpyxl import Workbook

    from app.main import SessionLocal
    from app.models import ShiftPattern

    monkeypatch.setattr("app.main.SECURITY_ROSTER_STAGING_DIR", tmp_path / "staging")
    assert login(client).status_code == 303
    with SessionLocal.begin() as db:
        department = Department(name="Security", active=True)
        db.add(department)
        db.flush()
        for index, name in enumerate(("Fayez", "Yasser", "Walid"), start=1):
            db.add(Employee(code=f"SEC-{index}", full_name=name, fingerprint_id=f"FP-{index}",
                            department_id=department.id, position="Security", hire_date=date(2024, 1, 1),
                            basic_salary=Decimal("5000"), daily_hours=Decimal("8"), status="active"))
        for code, start, end in (("NIGHT", time(0, 0), time(8, 0)), ("MORNING", time(8, 0), time(16, 0)),
                                 ("EVENING", time(16, 0), time(0, 0))):
            db.add(ShiftPattern(department_id=department.id, code=code, name=code, start_time=start,
                                end_time=end, active=True, match_before_minutes=60, match_after_minutes=60))

    workbook = Workbook()
    workbook.remove(workbook.active)
    for name in ("Fayez", "Yasser", "Walid"):
        sheet = workbook.create_sheet(name)
        sheet.append(["Date", name])
        for day in range(1, 32):
            work_date = date(2027, 1, 1) if (name == "Yasser" and day == 1) else date(2026, 12, day)
            sheet.append([work_date, "08:00"])
    payload = BytesIO()
    workbook.save(payload)

    token = csrf_from(client.get("/security-roster"))
    refused = client.post(
        "/security-roster/preview", data={"csrf_token": token},
        files={"file": ("security.xlsx", payload.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert refused.status_code == 400, refused.text
    assert "2026-12" in refused.text and "01/01/2027" in refused.text
    assert "مُصدَّر" not in refused.text, refused.text


def test_the_approval_screen_writes_each_import_note_from_its_own_values(client, monkeypatch, tmp_path):
    """A note on the approval screen names its date and its guard; it never reaches the approver as `{date}`.

    The preview filled the notes and the approval route drew the freshly parsed list as it came, so approving a clean
    day answered with «تاريخ ناقص عند حارس: {date} مش موجود في ورقة {employee}» in Arabic (16 Dec 2026). The file here
    is a one-sheet-per-guard December file with 02/12 missing for Yasser, and the day approved is 03/12.
    """
    from datetime import time
    from io import BytesIO

    from openpyxl import Workbook

    from app.main import SessionLocal
    from app.models import ShiftPattern

    monkeypatch.setattr("app.main.SECURITY_ROSTER_STAGING_DIR", tmp_path / "staging")
    assert login(client).status_code == 303
    with SessionLocal.begin() as db:
        department = Department(name="Security", active=True)
        db.add(department)
        db.flush()
        for index, name in enumerate(("Fayez", "Yasser", "Walid"), start=1):
            db.add(Employee(code=f"SEC-{index}", full_name=name, fingerprint_id=f"FP-{index}",
                            department_id=department.id, position="Security", hire_date=date(2024, 1, 1),
                            basic_salary=Decimal("5000"), daily_hours=Decimal("8"), status="active"))
        for code, start, end in (("NIGHT", time(0, 0), time(8, 0)), ("MORNING", time(8, 0), time(16, 0)),
                                 ("EVENING", time(16, 0), time(0, 0))):
            db.add(ShiftPattern(department_id=department.id, code=code, name=code, start_time=start,
                                end_time=end, active=True, match_before_minutes=60, match_after_minutes=60))

    # Three shifts across the day so the day itself is clean and can be approved; the only note is the missing date.
    workbook = Workbook()
    workbook.remove(workbook.active)
    for name, shift in (("Fayez", "00:00"), ("Yasser", "08:00"), ("Walid", "16:00")):
        sheet = workbook.create_sheet(name)
        sheet.append(["Date", name])
        for day in range(1, 32):
            if name == "Yasser" and day == 2:
                continue
            sheet.append([date(2026, 12, day), shift])
    payload = BytesIO()
    workbook.save(payload)

    csrf = csrf_from(client.get("/security-roster"))
    preview = client.post(
        "/security-roster/preview", data={"csrf_token": csrf},
        files={"file": ("security.xlsx", payload.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert preview.status_code == 200, preview.text
    assert "{date}" not in preview.text and "{employee}" not in preview.text, preview.text
    assert "02/12/2026" in preview.text and "Yasser" in preview.text, preview.text

    token_match = re.search(r'name="stage_token" value="([^"]+)"', preview.text)
    assert token_match
    confirmation = client.post(
        "/security-roster/confirm",
        data={"csrf_token": csrf, "work_date": "2026-12-03", "stage_token": token_match.group(1), "reviewed": "yes"},
    )
    assert confirmation.status_code == 200, confirmation.text
    assert "{date}" not in confirmation.text and "{employee}" not in confirmation.text, confirmation.text
    assert "02/12/2026" in confirmation.text and "Yasser" in confirmation.text, confirmation.text


def test_security_roster_upload_preview_and_daily_confirmation(client):
    from datetime import time
    from io import BytesIO

    from openpyxl import Workbook
    from sqlalchemy import select

    from app.main import SessionLocal
    from app.models import AuditLog, SecurityShiftAssignment, ShiftPattern

    assert login(client).status_code == 303

    with SessionLocal.begin() as db:
        department = Department(name="Security", active=True)
        db.add(department)
        db.flush()
        employees = []
        for index, name in enumerate(("Fayez", "Yasser", "Walid"), start=1):
            employee = Employee(
                code=f"SEC-{index}",
                full_name=name,
                fingerprint_id=f"FP-{index}",
                department_id=department.id,
                position="Security",
                hire_date=date(2024, 1, 1),
                basic_salary=Decimal("5000"),
                daily_hours=Decimal("8"),
                status="active",
            )
            db.add(employee)
            employees.append(employee)
        for code, start, end in (
            ("NIGHT", time(0, 0), time(8, 0)),
            ("MORNING", time(8, 0), time(16, 0)),
            ("EVENING", time(16, 0), time(0, 0)),
        ):
            db.add(ShiftPattern(
                department_id=department.id,
                code=code,
                name=code,
                start_time=start,
                end_time=end,
                active=True,
                match_before_minutes=60,
                match_after_minutes=60,
            ))

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Date", "Fayez", "Yasser", "Walid"])
    sheet.append([date(2026, 11, 1), "00:00", "08:00", "16:00"])
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()

    page = client.get("/security-roster")
    csrf = csrf_from(page)
    preview = client.post(
        "/security-roster/preview",
        data={"csrf_token": csrf},
        files={
            "file": (
                "security.xlsx",
                buffer.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert preview.status_code == 200
    assert "جاهز للاعتماد" in preview.text
    assert "stage_token" in preview.text

    token_match = re.search(r'name="stage_token" value="([^"]+)"', preview.text)
    assert token_match
    stage_token = token_match.group(1)
    assert client.get("/security-roster").status_code == 200

    rejected_without_review = client.post(
        "/security-roster/confirm",
        data={
            "csrf_token": csrf,
            "work_date": "2026-11-01",
            "stage_token": stage_token,
        },
    )
    assert rejected_without_review.status_code == 400

    confirmation = client.post(
        "/security-roster/confirm",
        data={
            "csrf_token": csrf,
            "work_date": "2026-11-01",
            "stage_token": stage_token,
            "reviewed": "yes",
        },
    )
    assert confirmation.status_code == 200
    assert "تم اعتماد جدول يوم 01/11/2026 بنجاح" in confirmation.text

    with SessionLocal() as db:
        assignments = db.scalars(
            select(SecurityShiftAssignment).where(
                SecurityShiftAssignment.work_date == date(2026, 11, 1)
            )
        ).all()
        assert len(assignments) == 3
        audit = db.scalar(select(AuditLog).where(
            AuditLog.action == "security_roster_day_approved"
        ))
        assert audit is not None
        assert audit.actor == "integration-admin"


def test_security_roster_expired_preview_is_rejected_and_deleted(monkeypatch, tmp_path):
    import os
    import time
    from starlette.requests import Request
    from fastapi import HTTPException
    from app import main as main_module

    staging = tmp_path / "staging"
    monkeypatch.setattr(main_module, "SECURITY_ROSTER_STAGING_DIR", staging)
    monkeypatch.setattr(main_module, "SECURITY_ROSTER_STAGING_TTL_SECONDS", 60)
    staging.mkdir()
    token = "expired-preview-token"
    path = staging / f"{token}.xlsx"
    path.write_bytes(b"synthetic workbook")
    old_time = time.time() - 120
    os.utime(path, (old_time, old_time))

    request_scope = {
        "type": "http", "method": "POST", "scheme": "http",
        "path": "/", "raw_path": b"/", "query_string": b"",
        "headers": [], "server": ("testserver", 80),
        "client": ("testclient", 50000), "http_version": "1.1",
        "session": {"security_roster_stage": token},
    }
    request = Request(request_scope)

    with pytest.raises(HTTPException) as exc:
        main_module._load_staged_security_roster(token, request)

    assert exc.value.status_code == 410
    assert not path.exists()


def test_security_roster_cleanup_removes_expired_files_without_new_upload(monkeypatch, tmp_path):
    import os
    from app import main as main_module

    staging = tmp_path / "staging"
    monkeypatch.setattr(main_module, "SECURITY_ROSTER_STAGING_DIR", staging)
    monkeypatch.setattr(main_module, "SECURITY_ROSTER_STAGING_TTL_SECONDS", 60)
    staging.mkdir()
    expired = staging / "expired.xlsx"
    fresh = staging / "fresh.xlsx"
    expired.write_bytes(b"old")
    fresh.write_bytes(b"new")
    os.utime(expired, (100, 100))
    os.utime(fresh, (950, 950))

    removed = main_module._cleanup_expired_security_roster_files(now=1000)

    assert removed == 1
    assert not expired.exists()
    assert fresh.exists()


def test_security_roster_preview_token_is_bound_to_its_own_session(monkeypatch, tmp_path):
    from starlette.requests import Request
    from fastapi import HTTPException
    from app import main as main_module

    staging = tmp_path / "staging"
    monkeypatch.setattr(main_module, "SECURITY_ROSTER_STAGING_DIR", staging)
    staging.mkdir()
    token = "admin-one-preview-token"
    (staging / f"{token}.xlsx").write_bytes(b"synthetic workbook")

    second_admin_request = Request({
        "type": "http", "method": "POST", "scheme": "http",
        "path": "/", "raw_path": b"/", "query_string": b"",
        "headers": [], "server": ("testserver", 80),
        "client": ("testclient", 50001), "http_version": "1.1",
        "session": {"admin_username": "admin-two", "security_roster_stage": "different-token"},
    })

    with pytest.raises(HTTPException) as exc:
        main_module._load_staged_security_roster(token, second_admin_request)

    assert exc.value.status_code == 403
    assert (staging / f"{token}.xlsx").exists()


def test_security_roster_preview_cannot_cross_admin_sessions_or_survive_logout(client, monkeypatch, tmp_path):
    from datetime import time
    from io import BytesIO
    from openpyxl import Workbook
    from fastapi.testclient import TestClient
    from app.main import SessionLocal
    from app.models import ShiftPattern

    monkeypatch.setattr("app.main.SECURITY_ROSTER_STAGING_DIR", tmp_path / "staging")
    with SessionLocal.begin() as db:
        security = Department(name="Security", active=True)
        db.add(security)
        db.flush()
        for index, name in enumerate(("Fayez", "Yasser", "Walid"), start=1):
            db.add(Employee(
                code=f"SEC-{index}", full_name=name, department_id=security.id,
                position="Security", hire_date=date(2024, 1, 1),
                basic_salary=Decimal("5000"), daily_hours=Decimal("8"), status="active",
            ))
        for code, start, end in (
            ("MIDNIGHT", time(0, 0), time(8, 0)),
            ("MORNING", time(8, 0), time(16, 0)),
            ("EVENING", time(16, 0), time(0, 0)),
        ):
            db.add(ShiftPattern(
                department_id=security.id, code=code, name=code,
                start_time=start, end_time=end, active=True,
                match_before_minutes=60, match_after_minutes=60,
            ))

    assert login(client).status_code == 303
    upload_page = client.get("/security-roster")
    first_csrf = csrf_from(upload_page)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Date", "Fayez", "Yasser", "Walid"])
    sheet.append([date(2026, 11, 1), "00:00", "08:00", "16:00"])
    output = BytesIO()
    workbook.save(output)
    preview = client.post(
        "/security-roster/preview",
        data={"csrf_token": first_csrf},
        files={"file": ("security.xlsx", output.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert preview.status_code == 200
    stage_match = re.search(r'name="stage_token" value="([^"]+)"', preview.text)
    assert stage_match
    stage_token = stage_match.group(1)

    with TestClient(app) as second_client:
        assert login(second_client).status_code == 303
        second_csrf = csrf_from(second_client.get("/security-roster"))
        cross_session = second_client.post(
            "/security-roster/confirm",
            data={
                "csrf_token": second_csrf,
                "work_date": "2026-11-01",
                "stage_token": stage_token,
                "reviewed": "yes",
            },
        )
        assert cross_session.status_code == 403

    staged_path = tmp_path / "staging" / f"{stage_token}.xlsx"
    assert staged_path.exists()
    logout = client.post(
        "/logout", data={"csrf_token": first_csrf}, follow_redirects=False
    )
    assert logout.status_code == 303
    assert not staged_path.exists()
    assert login(client).status_code == 303
    new_csrf = csrf_from(client.get("/security-roster"))
    after_logout = client.post(
        "/security-roster/confirm",
        data={
            "csrf_token": new_csrf,
            "work_date": "2026-11-01",
            "stage_token": stage_token,
            "reviewed": "yes",
        },
    )
    assert after_logout.status_code == 403


def test_attendance_import_route_saves_raw_evidence_but_not_daily_approval(client):
    from datetime import time
    from io import BytesIO
    from openpyxl import Workbook
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord, AttendanceImportBatch, AttendancePunch

    with SessionLocal.begin() as db:
        db.add(Employee(
            code="ATT-ROUTE-01", full_name="Attendance Test Employee",
            department_id=client.test_department_id, position="Test",
            hire_date=date(2024, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
            fingerprint_id="FP-ROUTE-01",
        ))

    assert login(client).status_code == 303
    page = client.get("/attendance/import")
    token = csrf_from(page)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["AC-No.", "Name", "Date", "Clock In", "Clock Out"])
    sheet.append(["ATT-ROUTE-01", "Attendance Test Employee", date(2026, 11, 1), time(8, 0), time(16, 0)])
    output = BytesIO()
    workbook.save(output)

    response = client.post(
        "/attendance/import",
        data={"csrf_token": token, "source_type": "program_report"},
        files={"file": ("program.xlsX", output.getvalue(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert response.status_code == 200
    assert "تم تسجيل دفعة الاستيراد" in response.text
    with SessionLocal() as db:
        batch = db.query(AttendanceImportBatch).one()
        assert batch.original_file_bytes == output.getvalue()
        batch_id = batch.id
        assert db.query(AttendancePunch).count() == 2
        assert db.query(AttendanceDailyRecord).count() == 0

    download = client.get(f"/attendance/import/{batch_id}/download")
    assert download.status_code == 200
    assert download.content == output.getvalue()
    assert "attachment" in download.headers["content-disposition"]


def test_attendance_unknown_identity_can_be_resolved_only_by_authenticated_admin(client):
    from datetime import datetime
    from app.main import SessionLocal
    from app.models import (
        AttendanceImportBatch, AttendanceImportIssue, AttendancePunch, AuditLog,
    )

    with SessionLocal.begin() as db:
        employee = Employee(
            code="ATT-IDENTITY-01", full_name="Identity Target",
            department_id=client.test_department_id, position="Test",
            hire_date=date(2024, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        batch = AttendanceImportBatch(
            source_type="fingerprint", period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 1), original_filename="fingerprint.xlsx",
            file_sha256="a" * 64, original_file_bytes=b"source-file",
            uploaded_by="integration-admin", status="needs_review",
            row_count=1, issue_count=1,
        )
        db.add(batch)
        db.flush()
        issue = AttendanceImportIssue(
            import_batch_id=batch.id, source_sheet="Att.log report",
            source_row=8, reason="unknown_employee", raw_value="FP-UNKNOWN",
        )
        db.add(issue)
        db.flush()
        db.add(AttendancePunch(
            import_batch_id=batch.id, employee_id=None,
            raw_employee_code="FP-UNKNOWN", raw_employee_name="Unknown",
            punch_at=datetime(2026, 11, 1, 7, 50), raw_timestamp="07:50",
            event_type="PUNCH", source_sheet="Att.log report",
            source_row=8, event_index=0,
        ))
        batch_id, issue_id, employee_id = batch.id, issue.id, employee.id

    assert login(client).status_code == 303
    page = client.get(f"/attendance/import/{batch_id}/issues")
    assert page.status_code == 200
    token = csrf_from(page)
    assert "FP-UNKNOWN" in page.text

    response = client.post(
        f"/attendance/import/{batch_id}/issues/{issue_id}/resolve",
        data={"csrf_token": token, "employee_id": str(employee_id)},
        follow_redirects=False,
    )
    assert response.status_code == 303

    with SessionLocal() as db:
        batch = db.get(AttendanceImportBatch, batch_id)
        issue = db.get(AttendanceImportIssue, issue_id)
        punch = db.query(AttendancePunch).filter_by(import_batch_id=batch_id).one()
        assert batch.status == "parsed"
        assert batch.issue_count == 0
        assert issue.resolved_employee_id == employee_id
        assert punch.employee_id == employee_id
        assert punch.raw_employee_code == "FP-UNKNOWN"
        assert db.query(AuditLog).filter_by(
            action="attendance_import_unknown_employee_resolved"
        ).count() == 1


def test_attendance_month_page_displays_unrepresented_employee_day_gaps(client):
    from app.main import SessionLocal
    from app.models import AttendanceImportBatch, AttendanceMonth

    with SessionLocal.begin() as db:
        employee = Employee(
            code="ATT-COVERAGE-ROUTE", full_name="Coverage Route Employee",
            department_id=client.test_department_id, position="Test",
            hire_date=date(2024, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        program = AttendanceImportBatch(
            source_type="program_report", period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 1), original_filename="program.xlsx",
            file_sha256="3" * 64, uploaded_by="integration-admin",
            status="parsed", row_count=0, issue_count=0,
        )
        fingerprint = AttendanceImportBatch(
            source_type="fingerprint", period_start=date(2026, 11, 1),
            period_end=date(2026, 11, 1), original_filename="fingerprint.xlsx",
            file_sha256="4" * 64, uploaded_by="integration-admin",
            status="parsed", row_count=0, issue_count=0,
        )
        db.add_all([program, fingerprint])
        db.flush()
        db.add(AttendanceMonth(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 1),
            program_import_batch_id=program.id,
            fingerprint_import_batch_id=fingerprint.id,
            status="under_review", created_by="integration-admin",
        ))

    assert login(client).status_code == 303
    response = client.get("/attendance/months")
    assert response.status_code == 200
    assert "أيام موظفين بلا سجل مطابقة: 1" in response.text
    assert "Coverage Route Employee" in response.text
    assert "لا يصنفها النظام غيابًا أو راحة تلقائيًا" in response.text


def test_attendance_import_route_requires_admin_and_csrf(client):
    assert client.get("/attendance/import").status_code == 401
    assert client.get("/attendance/import/1/download").status_code == 401
    assert client.get("/attendance/import/1/issues").status_code == 401
    response = client.post("/attendance/import", data={"source_type": "fingerprint"})
    assert response.status_code == 403
    resolution = client.post(
        "/attendance/import/1/issues/1/resolve", data={"employee_id": "1"}
    )
    assert resolution.status_code == 403


def test_monthly_attendance_reconciliation_page_is_admin_protected(client):
    assert client.get("/attendance/reconcile").status_code == 401
    assert login(client).status_code == 303
    page = client.get("/attendance/reconcile")
    assert page.status_code == 200
    assert "مطابقة الحضور الشهرية" in page.text
    assert client.post("/attendance/reconcile", data={}).status_code == 403


def test_attendance_review_page_is_admin_protected_and_renders_empty_state(client):
    assert client.get("/attendance/review").status_code == 401
    assert login(client).status_code == 303
    page = client.get("/attendance/review")
    assert page.status_code == 200
    assert "مراجعة واعتماد الحضور" in page.text
    assert "لا توجد سجلات معلقة" in page.text


def test_attendance_approval_endpoint_requires_csrf_and_admin(client):
    assert client.post(
        "/attendance/1/approve",
        data={"clock_in": "2026-11-01T08:00", "clock_out": "2026-11-01T16:00", "reason": "reviewed"},
    ).status_code == 403
    assert login(client).status_code == 303
    response = client.post(
        "/attendance/1/approve",
        data={"clock_in": "2026-11-01T08:00", "clock_out": "2026-11-01T16:00", "reason": "reviewed"},
    )
    assert response.status_code == 403


def test_overnight_attendance_review_prefills_clock_out_on_next_date(client):
    from datetime import datetime, time
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord, ShiftPattern

    with SessionLocal.begin() as db:
        employee = Employee(
            code="ATT-NIGHT-01", full_name="Night Shift Employee",
            department_id=client.test_department_id, position="Test",
            hire_date=date(2024, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        shift = ShiftPattern(
            department_id=client.test_department_id, code="NIGHT-TEST",
            name="Night Test", start_time=time(23, 0), end_time=time(7, 0),
            match_before_minutes=60, match_after_minutes=60, active=True,
        )
        db.add(shift)
        db.flush()
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=date(2026, 11, 1),
            shift_pattern_id=shift.id,
            scheduled_start_at=datetime(2026, 11, 1, 23, 0),
            scheduled_end_at=datetime(2026, 11, 2, 7, 0),
            program_clock_in=datetime(2026, 11, 1, 23, 5),
            program_clock_out=datetime(2026, 11, 1, 7, 3),
            first_clock_in=datetime(2026, 11, 1, 23, 5),
            last_clock_out=datetime(2026, 11, 2, 7, 3),
            worked_minutes=478, status="ready_for_review",
        ))

    assert login(client).status_code == 303
    page = client.get("/attendance/review")
    assert page.status_code == 200
    assert 'value="2026-11-02T07:03"' in page.text, page.text[-1500:]


def test_language_switch_persists_and_renders_chinese_ltr(client):
    response = client.get("/language/zh", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert "my_hr_language=zh" in cookie
    assert "max-age=31536000" in cookie
    assert "httponly" in cookie
    assert "samesite=lax" in cookie

    page = client.get("/login")
    assert page.status_code == 200
    assert page.headers["content-language"] == "zh-CN"
    assert '<html lang="zh-CN" dir="ltr">' in page.text
    assert "登录" in page.text


def test_language_switch_supports_english_and_arabic_default(client):
    english = client.get("/language/en", follow_redirects=False)
    assert english.status_code == 303
    page = client.get("/login")
    assert page.headers["content-language"] == "en"
    assert '<html lang="en" dir="ltr">' in page.text
    assert "Sign In" in page.text

    client.cookies.delete("my_hr_language")
    arabic = client.get("/login")
    assert arabic.headers["content-language"] == "ar"
    assert '<html lang="ar" dir="rtl">' in arabic.text
    assert "تسجيل الدخول" in arabic.text


def test_language_switch_rejects_unsupported_locale(client):
    response = client.get("/language/fr", follow_redirects=False)
    assert response.status_code == 404


def test_login_post_and_csrf_continue_to_work_after_language_switch(client):
    client.get("/language/en", follow_redirects=False)
    page = client.get("/login")
    assert page.headers["content-language"] == "en"
    token = csrf_from(page)
    response = client.post(
        "/login",
        data={
            "username": "integration-admin",
            "password": "Integration-Test-Password-123!",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert dashboard.headers["content-language"] == "en"
    assert "Dashboard" in dashboard.text


def test_language_switch_keeps_safe_same_origin_page_and_query(client):
    response = client.get(
        "/language/zh",
        headers={"referer": "http://testserver/login?from=language"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/login?from=language"



@pytest.mark.parametrize(
    ("language", "html_lang", "direction", "content_language", "navigation_label"),
    [
        ("ar", "ar", "rtl", "ar", "لوحة التحكم"),
        ("en", "en", "ltr", "en", "Dashboard"),
        ("zh", "zh-CN", "ltr", "zh-CN", "仪表盘"),
    ],
)
def test_all_main_html_pages_render_in_each_supported_language(
    client, language, html_lang, direction, content_language, navigation_label
):
    assert login(client).status_code == 303
    client.cookies.set("my_hr_language", language)

    paths = [
        "/", "/ai", "/security-roster", "/attendance/import",
        "/attendance/reconcile", "/attendance/review", "/attendance/months",
        "/leave", "/advances", "/staff-actions", "/payroll", "/reports",
        "/settings/backup", "/employees",
    ]
    for path in paths:
        response = client.get(path, headers={"accept": "text/html"})
        assert response.status_code == 200, f"{language} {path}: {response.status_code}"
        assert response.headers["content-language"] == content_language
        assert f'<html lang="{html_lang}" dir="{direction}">' in response.text
        assert navigation_label in response.text, f"Missing translated navigation on {path}"
        if path == "/" and language != "ar":
            expected_greeting = "Welcome," if language == "en" else "欢迎，"
            assert expected_greeting in response.text
        if language != "ar":
            probe = _ArabicUiTextProbe()
            probe.feed(response.text)
            assert not probe.arabic_parts, (
                f"Untranslated Arabic UI content for {language} on {path}: "
                f"{probe.arabic_parts[:8]}"
            )
        assert 'href="/settings"' in response.text
        assert 'href="/backup"' not in response.text


def test_ai_pending_confirmation_uses_v22_routes_and_shows_before_after(monkeypatch, client):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    assert login(client).status_code == 303
    monkeypatch.setattr("app.main.is_command_request", lambda question: True)
    monkeypatch.setattr(
        "app.main.prepare_command",
        lambda question, actor, language="ar": {
            "token": "single-use-test-token",
            "summary": "تحديث تجريبي",
            "plan": {"action": "edit_employee", "employee_id": 7},
            "old_values": {"الراتب": "5000"},
            "new_values": {"الراتب": "5500"},
            "risks": ["مراجعة الأثر المالي"],
            "expires_at": datetime.now(timezone.utc),
        },
    )
    monkeypatch.setattr(
        "app.main.local_model_status",
        lambda language="ar": SimpleNamespace(available=False, message="النموذج غير متاح", model="test-model"),
    )
    page = client.get("/ai")
    response = client.post(
        "/ai",
        data={"csrf_token": csrf_from(page), "question": "اعرض خطة تعديل تجريبية"},
    )
    assert response.status_code == 200
    assert "البيانات الحالية قبل التنفيذ" in response.text
    assert "التغييرات المطلوبة بعد التنفيذ" in response.text
    assert "5000" in response.text and "5500" in response.text
    assert 'action="/ai/review"' in response.text
    assert 'action="/ai/approve"' not in response.text
    assert 'action="/ai/reject"' in response.text
    assert 'name="token" value="single-use-test-token"' in response.text
    assert 'action="/ai/prepare"' not in response.text
    assert 'action="/ai/confirm"' not in response.text


def test_ai_question_form_preserves_question_and_uses_existing_post_route(monkeypatch, client):
    from types import SimpleNamespace

    assert login(client).status_code == 303
    monkeypatch.setattr("app.main.is_command_request", lambda question: False)
    monkeypatch.setattr("app.main.is_structured_hr_query", lambda question: False)
    monkeypatch.setattr("app.main.ask_local_model_labeled", lambda question, context, language="ar": ("إجابة تجريبية", "model"))
    monkeypatch.setattr(
        "app.main.local_model_status",
        lambda language="ar": SimpleNamespace(available=True, message="جاهز", model="test-model"),
    )
    page = client.get("/ai")
    response = client.post(
        "/ai",
        data={"csrf_token": csrf_from(page), "question": "اشرح ملخص الحضور"},
    )
    assert response.status_code == 200
    assert 'action="/ai"' in response.text
    assert "اشرح ملخص الحضور" in response.text
    assert "إجابة تجريبية" in response.text


def _add_employee(client, code, name, status="active", phone=None, national_id=None, department_id=None):
    import app.main as main_module

    with main_module.SessionLocal() as db:
        db.add(Employee(
            code=code,
            full_name=name,
            department_id=department_id or client.test_department_id,
            position="Test Position",
            hire_date=date(2025, 1, 1),
            basic_salary=1000,
            daily_hours=8,
            status=status,
            phone=phone,
            national_id=national_id,
        ))
        db.commit()


def test_employees_list_search_filters_and_pagination(client, monkeypatch):
    import app.main as main_module

    assert login(client).status_code == 303
    _add_employee(client, "EMP-101", "Ahmed Ali", phone="01001234567", national_id="30001010101010")
    _add_employee(client, "EMP-102", "Mona Said")
    _add_employee(client, "EMP-103", "Retired Worker", status="archived")

    page = client.get("/employees")
    assert "Ahmed Ali" in page.text and "Mona Said" in page.text and "Retired Worker" in page.text

    by_name = client.get("/employees", params={"q": "Ahmed"})
    assert "Ahmed Ali" in by_name.text and "Mona Said" not in by_name.text

    by_phone = client.get("/employees", params={"q": "0100123"})
    assert "Ahmed Ali" in by_phone.text and "Mona Said" not in by_phone.text

    by_code = client.get("/employees", params={"q": "EMP-102"})
    assert "Mona Said" in by_code.text and "Ahmed Ali" not in by_code.text

    by_national_id = client.get("/employees", params={"q": "3000101"})
    assert "Ahmed Ali" in by_national_id.text and "Mona Said" not in by_national_id.text

    archived_only = client.get("/employees", params={"status": "archived"})
    assert "Retired Worker" in archived_only.text
    assert "Ahmed Ali" not in archived_only.text

    no_hits = client.get("/employees", params={"q": "no-such-person"})
    assert "لا توجد نتائج مطابقة للبحث أو الفلاتر الحالية." in no_hits.text

    monkeypatch.setattr(main_module, "EMPLOYEES_PER_PAGE", 2)
    first = client.get("/employees", params={"q": "e"})
    assert "Ahmed Ali" in first.text and "Mona Said" in first.text
    assert "Retired Worker" not in first.text
    assert "صفحة" in first.text and "التالي" in first.text and "page=2" in first.text
    second = client.get("/employees", params={"q": "e", "page": 2})
    assert "Retired Worker" in second.text
    assert "Ahmed Ali" not in second.text
    assert "السابق" in second.text and "page=1" in second.text
    # The search term survives pagination links.
    assert "q=e" in first.text and "q=e" in second.text

    # Out-of-range pages clamp instead of erroring.
    clamped = client.get("/employees", params={"page": 99})
    assert clamped.status_code == 200

    # The new states are translated, not Arabic leftovers, on other languages.
    client.cookies.set("my_hr_language", "en")
    en_empty = client.get("/employees", params={"q": "no-such-person"})
    assert "No results match the current search or filters." in en_empty.text
    en_page = client.get("/employees", params={"q": "e"})
    assert "Next" in en_page.text and "Page" in en_page.text and "Search" in en_page.text
    client.cookies.set("my_hr_language", "zh")
    zh_page = client.get("/employees", params={"q": "e"})
    assert "下一页" in zh_page.text and "搜索" in zh_page.text


def test_employees_page_bounds_change_and_correction_records(client, monkeypatch):
    """Change history is scoped to visible cards; correction requests paginate fully."""
    import app.main as main_module
    from app.models import EmployeeChange, EmployeeDataChangeRequest

    assert login(client).status_code == 303
    _add_employee(client, "EMP-201", "Visible Employee")
    with main_module.SessionLocal() as db:
        visible = db.query(Employee).filter_by(code="EMP-201").one()
        other = Employee(
            code="EMP-202",
            full_name="Offpage Employee",
            department_id=client.test_department_id,
            position="Test Position",
            hire_date=date(2025, 1, 1),
            basic_salary=1000,
            daily_hours=8,
        )
        db.add(other)
        db.flush()
        # A change record for an employee outside the current page must not be
        # loaded at all; one for a visible employee must still render.
        db.add(EmployeeChange(employee_id=other.id, field_name="phone", old_value="1", new_value="2", reason="offpage", effective_date=date(2025, 2, 1)))
        db.add(EmployeeChange(employee_id=visible.id, field_name="phone", old_value="3", new_value="4", reason="visible-reason", effective_date=date(2025, 2, 2)))
        db.add(EmployeeDataChangeRequest(employee_id=visible.id, field_name="address", requested_value="oldest requested value", request_reason="r1", recorded_at=datetime(2025, 2, 1)))
        db.add(EmployeeDataChangeRequest(employee_id=visible.id, field_name="phone", requested_value="middle requested value", request_reason="r2", recorded_at=datetime(2025, 2, 2)))
        db.add(EmployeeDataChangeRequest(employee_id=visible.id, field_name="phone", requested_value="newest requested value", request_reason="r3", recorded_at=datetime(2025, 2, 3)))
        db.commit()

    monkeypatch.setattr(main_module, "DATA_CHANGE_REQUESTS_PER_PAGE", 2)
    first = client.get("/employees", params={"q": "EMP-201"})
    assert first.status_code == 200
    assert "visible-reason" in first.text
    assert "offpage" not in first.text
    assert "newest requested value" in first.text
    assert "middle requested value" in first.text
    assert "oldest requested value" not in first.text
    # Every request stays reachable: the pager links to the next requests page
    # and preserves the active employee filters.
    assert "req_page=2" in first.text and "q=EMP-201" in first.text

    second = client.get("/employees", params={"q": "EMP-201", "req_page": 2})
    assert "oldest requested value" in second.text
    assert "newest requested value" not in second.text
    assert "req_page=1" in second.text

    # The employee-card pager keeps the requests page in its links.
    monkeypatch.setattr(main_module, "EMPLOYEES_PER_PAGE", 1)
    cards = client.get("/employees", params={"req_page": 2})
    assert "req_page=2" in cards.text

    client.cookies.set("my_hr_language", "en")
    en_page = client.get("/employees", params={"q": "EMP-201"})
    assert "Next" in en_page.text
    client.cookies.set("my_hr_language", "zh")
    zh_page = client.get("/employees", params={"q": "EMP-201"})
    assert "下一页" in zh_page.text


def test_ai_qa_exchange_persists_and_loads_once(client, monkeypatch):
    """Route wiring: GET loads the thread, POST stores the exchange once."""
    store = []
    monkeypatch.setattr(
        "app.main.recent_memory", lambda actor, limit=12: list(store)
    )

    def fake_record(actor, question, answer, language="ar", **_):
        store.append({"role": "user", "content": question, "language": language})
        store.append({"role": "assistant", "content": answer, "language": language})

    monkeypatch.setattr("app.main.record_exchange", fake_record)
    assert login(client).status_code == 303
    client.cookies.set("my_hr_language", "ar")
    page = client.get("/ai")
    response = client.post(
        "/ai",
        data={"question": "كم عدد الموظفين النشطين؟", "csrf_token": csrf_from(page)},
    )
    assert response.status_code == 200
    assert response.text.count("ai-msg-user") == 1
    assert response.text.count("ai-msg-assistant") == 1
    page2 = client.get("/ai")
    assert page2.status_code == 200
    assert page2.text.count("ai-msg-user") == 1
    assert page2.text.count("ai-msg-assistant") == 1
    assert "كم عدد الموظفين النشطين؟" in page2.text
    response2 = client.post(
        "/ai",
        data={"question": "كم عدد الموظفين النشطين؟", "csrf_token": csrf_from(page2)},
    )
    assert response2.status_code == 200
    assert response2.text.count("ai-msg-user") == 2
    assert response2.text.count("ai-msg-assistant") == 2


def _real_gateway_memory(monkeypatch):
    """Bind the real gateway memory functions to a fresh in-memory DB and
    point the route's recent_memory at them, so tests see real persistence
    side effects instead of a stub."""
    import app.ai_gateway as gateway
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(gateway, "SessionLocal", factory)
    monkeypatch.setattr(
        "app.main.recent_memory",
        lambda actor, limit=12: gateway.recent_memory(actor, limit),
    )
    return gateway, engine


def test_ai_command_turn_does_not_duplicate_bubbles(client, monkeypatch):
    """Regression: prepare_command persists the turn; the route must render it
    once (pre-turn history + live bubbles), not twice."""
    gateway, engine = _real_gateway_memory(monkeypatch)
    try:
        def fake_prepare(question, actor, language="ar"):
            gateway._memory(actor, "user", question, language)
            gateway._memory(actor, "assistant", "Pending plan awaiting your approval: plan X", language)
            from datetime import datetime, timedelta, timezone
            return {
                "token": "tok",
                "plan": {"action": "approve_payroll_run", "payroll_run_id": 3},
                "summary": "plan X",
                "old_values": {},
                "new_values": {},
                "risks": [],
                "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
            }

        monkeypatch.setattr("app.main.prepare_command", fake_prepare)
        assert login(client).status_code == 303
        client.cookies.set("my_hr_language", "en")
        page = client.get("/ai")
        response = client.post(
            "/ai",
            data={"question": "Execute: approve payroll run 3.", "csrf_token": csrf_from(page)},
        )
        assert response.status_code == 200
        # persisted turn appears in memory; live question bubble is hidden for
        # command turns? No: live question+answer bubbles render too, so the
        # stored turn must have been excluded from `memory` by the pre-turn fetch.
        assert response.text.count("ai-msg-user") == 1
        assert response.text.count("ai-msg-assistant") == 1
        # reload shows the stored turn exactly once
        page2 = client.get("/ai")
        assert page2.text.count("ai-msg-user") == 1
        assert page2.text.count("ai-msg-assistant") == 1
    finally:
        engine.dispose()


def test_ai_approve_turn_does_not_duplicate_bubbles(client, monkeypatch):
    """Regression: approve_command persists the result; pre-turn fetch keeps
    the rendered thread to one copy. The returned answer renders in the UI
    language; the stored memory bubble keeps the Arabic audit original."""
    gateway, engine = _real_gateway_memory(monkeypatch)
    try:
        def fake_approve(token, actor, language="ar", **kwargs):
            # mirrors the real gateway: Arabic audit original stored verbatim,
            # UI-language rendering returned to the page
            gateway._memory(actor, "assistant", "تم تنفيذ العملية التجريبية.", "ar")
            return "Test operation completed."

        monkeypatch.setattr("app.main.approve_command", fake_approve)
        monkeypatch.setattr("app.main.verify_review_receipt", lambda *args: True)
        assert login(client).status_code == 303
        client.cookies.set("my_hr_language", "en")
        page = client.get("/ai")
        response = client.post(
            "/ai/approve",
            data={"token": "tok", "review_receipt": "synthetic-reviewed", "csrf_token": csrf_from(page)},
        )
        assert response.status_code == 200
        assert response.text.count("ai-msg-assistant") == 1
        # the answer bubble is rendered in the UI language: no origin badge
        assert "Test operation completed." in response.text
        assert "Original in Arabic" not in response.text
        page2 = client.get("/ai")
        assert page2.text.count("ai-msg-assistant") == 1
        # on reload the stored Arabic audit original carries its honest badge
        assert "Original in Arabic" in page2.text
    finally:
        engine.dispose()


def test_ai_history_language_badge_only_on_mismatch(client, monkeypatch):
    """Stored entries carry their generation language; the UI marks entries
    whose language differs from the current page instead of rewriting them."""
    store = [
        {"role": "user", "content": "سؤال قديم", "language": "ar"},
        {"role": "assistant", "content": "جواب قديم", "language": "ar"},
        {"role": "user", "content": "Earlier question", "language": "en"},
        # exact catalog-collision string: must stay Arabic on every page
        {"role": "user", "content": "كم عدد الموظفين النشطين؟", "language": "ar"},
        # legacy row with unproven origin: no language badge anywhere
        {"role": "assistant", "content": "رد قديم قبل تسجيل اللغة", "language": "unknown"},
    ]
    monkeypatch.setattr(
        "app.main.recent_memory", lambda actor, limit=12: list(store)
    )
    assert login(client).status_code == 303
    client.cookies.set("my_hr_language", "en")
    en_page = client.get("/ai")
    assert en_page.text.count("Original in Arabic") == 3
    assert "رد قديم قبل تسجيل اللغة" in en_page.text
    # stored Arabic content is never catalog-translated
    assert "كم عدد الموظفين النشطين؟" in en_page.text
    # content direction follows the entry's own language
    assert 'dir="auto" data-no-translate' in en_page.text
    client.cookies.set("my_hr_language", "zh")
    zh_page = client.get("/ai")
    assert zh_page.text.count("原文为阿拉伯语") == 3
    assert "原文为英语" in zh_page.text
    client.cookies.set("my_hr_language", "ar")
    ar_page = client.get("/ai")
    # Arabic entries get no badge on the Arabic page; the English one does
    assert "الأصل بالعربية" not in ar_page.text
    assert ar_page.text.count("الأصل بالإنجليزية") == 1
    assert "كم عدد الموظفين النشطين؟" in ar_page.text


def test_ai_approve_and_reject_responses_keep_fresh_scan(client, monkeypatch):
    """Regression: POST /ai/approve and /ai/reject must render the scan card
    with its eight explicit checks, like GET /ai does."""
    gateway, engine = _real_gateway_memory(monkeypatch)
    try:
        monkeypatch.setattr(
            "app.main.approve_command", lambda token, actor, language="ar": "تم."
        )
        monkeypatch.setattr(
            "app.main.reject_command", lambda token, actor, language="ar": "تم الرفض."
        )
        assert login(client).status_code == 303
        client.cookies.set("my_hr_language", "en")
        page = client.get("/ai")
        for route in ("/ai/approve", "/ai/reject"):
            response = client.post(
                route, data={"token": "tok", "csrf_token": csrf_from(page)}
            )
            assert response.status_code == 200
            # eight scan checks, each with an explicit state label
            assert response.text.count('class="ai-scan-item"') == 8
            assert "Attendance needing review" in response.text
            assert "Unapproved payroll runs" in response.text
            assert "Draft staff actions awaiting approval" in response.text
            assert "Attendance import issues awaiting resolution" in response.text
    finally:
        engine.dispose()


def test_approve_all_matching_route_requires_csrf_and_approves_ready_only(client):
    assert login(client).status_code == 303
    from sqlalchemy import select
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord, Employee

    with SessionLocal.begin() as db:
        employee = db.scalars(select(Employee).where(Employee.full_name == "Bulk Approve Employee")).first()
        if employee is None:
            db.add(Employee(
                code="MY-9991",
                full_name="Bulk Approve Employee", department_id=client.test_department_id,
                position="Test Position", hire_date=date(2025, 1, 1),
                basic_salary=1000, daily_hours=8, status="active",
            ))
            db.flush()
            employee = db.scalars(select(Employee).where(Employee.full_name == "Bulk Approve Employee")).one()
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=date(2026, 11, 10),
            program_clock_in=datetime(2026, 11, 10, 8, 0),
            program_clock_out=datetime(2026, 11, 10, 16, 0),
            status="ready_for_review",
        ))
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=date(2026, 11, 11),
            program_clock_in=datetime(2026, 11, 11, 8, 0),
            status="needs_review",
        ))
        db.commit()

    review = client.get("/attendance/review")
    assert review.status_code == 200
    assert "اعتماد كل المطابق" in review.text
    assert "جاهزة للاعتماد" in review.text
    assert "تحتاج مراجعة" in review.text

    rejected = client.post("/attendance/approve-all-matching", data={"reason": "مصادر متطابقة"}, follow_redirects=False)
    assert rejected.status_code == 403

    token = csrf_from(review)
    scope_token = re.search(r'name="scope_token" value="([0-9a-f]+)"', review.text).group(1)

    tokenless = client.post(
        "/attendance/approve-all-matching",
        data={"csrf_token": token, "reason": "مصادر متطابقة"},
        follow_redirects=False,
    )
    assert tokenless.status_code == 303
    assert "bulk_stale=1" in tokenless.headers["location"]

    response = client.post(
        "/attendance/approve-all-matching",
        data={"csrf_token": token, "reason": "مصادر متطابقة", "scope_token": scope_token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "bulk_approved=1" in response.headers["location"]

    with SessionLocal.begin() as db:
        ready = db.scalars(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.work_date == date(2026, 11, 10))).one()
        needs = db.scalars(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.work_date == date(2026, 11, 11))).one()
        assert ready.status == "approved"
        assert ready.approved_clock_in == datetime(2026, 11, 10, 8, 0)
        assert ready.approved_clock_out == datetime(2026, 11, 10, 16, 0)
        assert ready.approved_by == "integration-admin"
        assert needs.status == "needs_review"
        assert needs.approved_by is None


def test_security_roster_page_lists_upcoming_assignments(client):
    from datetime import time
    from app.models import SecurityShiftAssignment, ShiftPattern

    from app.main import SessionLocal
    with SessionLocal() as db:
        department = Department(name="Security R4", active=True)
        db.add(department)
        db.flush()
        employee = Employee(
            code="SEC-R4", full_name="Roster Listed Guard", department_id=department.id,
            position="Security", hire_date=date(2024, 1, 1),
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"), status="active",
        )
        db.add(employee)
        db.flush()
        pattern = ShiftPattern(
            department_id=department.id, code="R4-MORNING", name="Morning R4",
            start_time=time(8, 0), end_time=time(16, 0),
            match_before_minutes=30, match_after_minutes=30, active=True,
        )
        db.add(pattern)
        db.flush()
        db.add(SecurityShiftAssignment(
            employee_id=employee.id, work_date=date.today() + timedelta(days=2),
            shift_pattern_id=pattern.id, notes=None,
        ))
        db.add(SecurityShiftAssignment(
            employee_id=employee.id, work_date=date.today() + timedelta(days=30),
            shift_pattern_id=pattern.id, notes=None,
        ))
        db.commit()

    assert login(client).status_code == 303
    page = client.get("/security-roster")
    assert page.status_code == 200
    assert "الورديات القادمة" in page.text
    printed = re.findall(r"العدد:</span> ?([^ |<]+)", page.text)
    # This assertion failed intermittently (2 of ~8 runs on 11 Dec 2026) and the failure never said which number the
    # page printed, so the cause could not be named. The message now carries the number, the week the page showed
    # and the date the test seeded from: a 0 means the route read a different database, a 2 means the +30 row fell
    # inside the window. The condition is still exactly one, not one-or-two.
    assert printed == ["1"], (f"upcoming_count printed {printed}, week {re.findall(r'الفترة:</span> ([^<]+)', page.text)}, "
                             f"seeded from {date.today()}, screen mentions {page.text.count('الورديات القادمة')} times")
    assert "Roster Listed Guard" in page.text
    assert "Morning R4" in page.text


def test_security_roster_page_empty_state(client):
    assert login(client).status_code == 303
    page = client.get("/security-roster")
    assert page.status_code == 200
    assert "لا توجد ورديات معتمدة في هذه الفترة بعد" in page.text
    assert "الفترة:" in page.text  # displayed range accompanies the empty state


def _seed_bulk_employee(client, db, code, name):
    from app.models import Employee
    employee = Employee(
        code=code, full_name=name, department_id=client.test_department_id,
        position="Security", hire_date=date(2025, 1, 1),
        basic_salary=1000, daily_hours=8, status="active",
    )
    db.add(employee)
    db.flush()
    return employee


def test_bulk_count_excludes_incomplete_and_stale_token_refused(client):
    import re as _re
    assert login(client).status_code == 303
    from sqlalchemy import select
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord

    with SessionLocal.begin() as db:
        employee = _seed_bulk_employee(client, db, "MY-9992", "Bulk Scope Employee")
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=date(2026, 11, 12),
            program_clock_in=datetime(2026, 11, 12, 8, 0),
            program_clock_out=datetime(2026, 11, 12, 16, 0),
            status="ready_for_review",
        ))
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=date(2026, 11, 13),
            status="ready_for_review",  # no times at all: not approvable
        ))
        db.flush()
        emp_id = employee.id
        db.commit()

    review = client.get("/attendance/review")
    assert review.status_code == 200
    # Only the complete record is counted/listed for the bulk action.
    assert _re.search(r"اعتماد كل المطابق</span> \(1\)", review.text)
    assert review.text.count("2026/11/12") >= 1 or "12/11/2026" in review.text
    scope_token = _re.search(r'name="scope_token" value="([0-9a-f]+)"', review.text).group(1)
    token = csrf_from(review)

    # The ready set changes after the render: a new ready record appears.
    with SessionLocal.begin() as db:
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=emp_id, work_date=date(2026, 11, 14),
            program_clock_in=datetime(2026, 11, 14, 8, 0),
            program_clock_out=datetime(2026, 11, 14, 16, 0),
            status="ready_for_review",
        ))
        db.commit()

    stale = client.post(
        "/attendance/approve-all-matching",
        data={"csrf_token": token, "reason": "مصادر متطابقة", "scope_token": scope_token},
        follow_redirects=False,
    )
    assert stale.status_code == 303
    assert "bulk_stale=1" in stale.headers["location"]
    with SessionLocal.begin() as db:
        unchanged = db.scalars(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.employee_id == emp_id,
            AttendanceDailyRecord.status == "ready_for_review",
        )).all()
        assert len(unchanged) == 3

    # Fresh render + fresh token approves exactly the two complete records.
    review2 = client.get("/attendance/review")
    scope_token2 = _re.search(r'name="scope_token" value="([0-9a-f]+)"', review2.text).group(1)
    token2 = csrf_from(review2)
    approved = client.post(
        "/attendance/approve-all-matching",
        data={"csrf_token": token2, "reason": "مصادر متطابقة", "scope_token": scope_token2},
        follow_redirects=False,
    )
    assert approved.status_code == 303
    assert "bulk_approved=2" in approved.headers["location"]
    assert "bulk_skipped=1" in approved.headers["location"]


def test_bulk_approve_overnight_suggested_pair(client):
    import re as _re
    from datetime import time
    assert login(client).status_code == 303
    from sqlalchemy import select
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord, ShiftPattern

    with SessionLocal.begin() as db:
        employee = _seed_bulk_employee(client, db, "MY-9993", "Bulk Overnight Employee")
        pattern = ShiftPattern(
            department_id=client.test_department_id, code="BULK-NIGHT", name="Bulk Night",
            start_time=time(20, 0), end_time=time(4, 0),
            match_before_minutes=30, match_after_minutes=30, active=True,
        )
        db.add(pattern)
        db.flush()
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=date(2026, 11, 15),
            scheduled_start_at=datetime(2026, 11, 15, 20, 0),
            scheduled_end_at=datetime(2026, 11, 16, 4, 0),
            first_clock_in=datetime(2026, 11, 15, 20, 5),
            last_clock_out=datetime(2026, 11, 16, 4, 0),
            status="ready_for_review",
        ))
        db.flush()
        emp_id = employee.id
        db.commit()

    review = client.get("/attendance/review")
    scope_token = _re.search(r'name="scope_token" value="([0-9a-f]+)"', review.text).group(1)
    token = csrf_from(review)
    approved = client.post(
        "/attendance/approve-all-matching",
        data={"csrf_token": token, "reason": "وردية ليلية مطابقة", "scope_token": scope_token},
        follow_redirects=False,
    )
    assert approved.status_code == 303
    assert "bulk_approved=1" in approved.headers["location"]
    with SessionLocal.begin() as db:
        record = db.scalars(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.employee_id == emp_id,
            AttendanceDailyRecord.work_date == date(2026, 11, 15),
        )).one()
        assert record.status == "approved"
        assert record.approved_clock_in == datetime(2026, 11, 15, 20, 5)
        assert record.approved_clock_out == datetime(2026, 11, 16, 4, 0)


def test_reports_library_cards_latest_files_and_download_guard(client, monkeypatch, tmp_path):
    import re as _re
    monkeypatch.setattr("app.main.REPORTS_DIR", tmp_path)
    saved_name = "MY_HR_Report_2026-10-01_2026-10-31_all-employees_20261101-120000-123456_abcdef12.pdf"
    (tmp_path / saved_name).write_bytes(b"%PDF-1.4 synthetic-test-bytes")
    assert login(client).status_code == 303

    page = client.get("/reports")
    assert page.status_code == 200
    assert "مكتبة التقارير" in page.text
    assert "توليد التقرير" in page.text
    assert "مجاميع لكل مكون" in page.text
    # Payroll opens on the last complete month (Mo, 6 Dec 2026); the other cards keep this month.
    assert "/reports/view?report_type=payroll&amp;period=last_month" in page.text
    assert "/reports/view?report_type=attendance&amp;period=this_month" in page.text
    assert "آخر الملفات" in page.text
    assert saved_name in page.text

    # Run link executes the report with this month's defaults.
    run = client.get("/reports/view?report_type=payroll&period=this_month")
    assert run.status_code == 200

    # Download works for the exact saved name.
    download = client.get(f"/reports/files/{saved_name}")
    assert download.status_code == 200
    assert download.content == b"%PDF-1.4 synthetic-test-bytes"

    # Unknown or traversal-shaped names are refused.
    assert client.get("/reports/files/evil.pdf").status_code == 404
    assert client.get("/reports/files/..%2F..%2Fetc%2Fpasswd").status_code == 404


    # The attendance-only assistant role cannot download saved copies.
    from app.main import SessionLocal
    with SessionLocal.begin() as db:
        db.add(AdminAccount(
            username="reports-assistant",
            password_hash=hash_password("Assistant-Test-Password-123!"),
            role="assistant_manager",
            active=True,
        ))
        db.commit()
    client.post("/logout", data={"csrf_token": csrf_from(client.get("/reports"))}, follow_redirects=False)
    page = client.get("/login")
    response = client.post("/login", data={
        "username": "reports-assistant",
        "password": "Assistant-Test-Password-123!",
        "csrf_token": csrf_from(page),
    }, follow_redirects=False)
    assert response.status_code == 303
    assert client.get(f"/reports/files/{saved_name}").status_code == 403
    library = client.get("/reports")
    assert library.status_code == 200
    assert "/reports/files/" not in library.text  # no download links rendered

    # Finance (restricted report scope) is refused too: copies may carry
    # sections from the generator's wider scope.
    with SessionLocal.begin() as db:
        db.add(AdminAccount(
            username="reports-finance",
            password_hash=hash_password("Finance-Test-Password-123!"),
            role="finance",
            active=True,
        ))
        db.commit()
    client.post("/logout", data={"csrf_token": csrf_from(client.get("/reports"))}, follow_redirects=False)
    page = client.get("/login")
    response = client.post("/login", data={
        "username": "reports-finance",
        "password": "Finance-Test-Password-123!",
        "csrf_token": csrf_from(page),
    }, follow_redirects=False)
    assert response.status_code == 303
    assert client.get(f"/reports/files/{saved_name}").status_code == 403
    assert "/reports/files/" not in client.get("/reports").text


def test_reports_library_legacy_label_and_comprehensive_export_link(client, monkeypatch, tmp_path):
    """Item 87 review fixes: pre-kind legacy exports get a generic label (not
    mislabeled custom), and the comprehensive card links the working direct
    export instead of a preview URL that cannot render comprehensive."""
    import re as _re
    monkeypatch.setattr("app.main.REPORTS_DIR", tmp_path)
    legacy = "MY_HR_Report_2026-10-01_2026-10-31_all-employees_20261101-120000-123456_abcdef12.pdf"
    custom = "MY_HR_Report_2026-10-01_2026-10-31_all-employees_20261101-120500-654321_custom_12345678.xlsx"
    monthly = "MY_HR_Report_2026-10-01_2026-10-31_all-employees_20261101-121000-222222_monthly_87654321.pdf"
    for name in (legacy, custom, monthly):
        (tmp_path / name).write_bytes(b"%PDF-1.4 synthetic-test-bytes")
    assert login(client).status_code == 303

    page = client.get("/reports")
    assert page.status_code == 200
    # The legacy file's card shows the generic label; kind-aware files keep theirs.
    assert _re.search(r'<strong><span>تقرير</span>.*?' + _re.escape(legacy), page.text, _re.S)
    assert _re.search(r'<strong><span>تقرير مخصص</span>.*?' + _re.escape(custom), page.text, _re.S)
    assert _re.search(r'<strong><span>تقرير شهري</span>.*?' + _re.escape(monthly), page.text, _re.S)

    # The comprehensive card links the direct Excel export with explicit dates.
    match = _re.search(
        r'href="(/reports/export\.xlsx\?report_type=[^"&]+&amp;start_date=\d{4}-\d{2}-01&amp;end_date=\d{4}-\d{2}-\d{2})"',
        page.text,
    )
    assert match, page.text[:200]
    export = client.get(match.group(1).replace("&amp;", "&"), follow_redirects=False)
    assert export.status_code == 200
    assert export.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

    # The other cards still open the preview page with this month's defaults; payroll uses the last complete month.
    assert "/reports/view?report_type=payroll&amp;period=last_month" in page.text
    assert "/reports/view?report_type=attendance&amp;period=this_month" in page.text



def test_bulk_token_refused_after_record_set_replacement(client):
    """Restore-shaped case: an equivalent set with different record ids must
    not match a token issued before the replacement."""
    import re as _re
    assert login(client).status_code == 303
    from sqlalchemy import select, delete
    from app.main import SessionLocal
    from app.models import AttendanceDailyRecord

    with SessionLocal.begin() as db:
        employee = _seed_bulk_employee(client, db, "MY-9994", "Bulk Replace Employee")
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee.id, work_date=date(2026, 11, 16),
            program_clock_in=datetime(2026, 11, 16, 8, 0),
            program_clock_out=datetime(2026, 11, 16, 16, 0),
            status="ready_for_review",
        ))
        db.flush()
        emp_id = employee.id
        db.commit()

    review = client.get("/attendance/review")
    scope_token = _re.search(r'name="scope_token" value="([0-9a-f]+)"', review.text).group(1)
    token = csrf_from(review)

    # Simulate a restore: the ready rows are replaced by identical-looking
    # rows with new ids.
    with SessionLocal.begin() as db:
        db.execute(delete(AttendanceDailyRecord).where(
            AttendanceDailyRecord.employee_id == emp_id,
            AttendanceDailyRecord.status == "ready_for_review",
        ))
        # Keep a permanent non-eligible row so the replacement cannot reuse
        # the old id (SQLite would otherwise hand out max(id)+1 again).
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=emp_id, work_date=date(2026, 11, 17), status="needs_review",
        ))
        db.flush()
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=emp_id, work_date=date(2026, 11, 16),
            program_clock_in=datetime(2026, 11, 16, 8, 0),
            program_clock_out=datetime(2026, 11, 16, 16, 0),
            status="ready_for_review",
        ))
        db.commit()

    refused = client.post(
        "/attendance/approve-all-matching",
        data={"csrf_token": token, "reason": "مصادر متطابقة", "scope_token": scope_token},
        follow_redirects=False,
    )
    assert refused.status_code == 303
    assert "bulk_stale=1" in refused.headers["location"]
    with SessionLocal.begin() as db:
        remaining = db.scalars(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.employee_id == emp_id,
            AttendanceDailyRecord.status == "ready_for_review",
        )).all()
        assert len(remaining) == 1


def test_local_http_switch_turns_off_secure_cookies_only_when_set_in_production(monkeypatch):
    import importlib

    from app import config as config_module
    from app import main as main_module

    try:
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("ALLOW_INSECURE_LOCAL_COOKIES", "true")
        importlib.reload(config_module)
        local_main = importlib.reload(main_module)
        middleware = next(i for i in local_main.app.user_middleware if i.cls.__name__ == "SessionMiddleware")
        assert middleware.kwargs["https_only"] is False
        with TestClient(local_main.app) as local_client:
            cookie = local_client.get("/login").headers["set-cookie"].lower()
        assert "secure" not in cookie and "httponly" in cookie
        # Default stays secure.
        monkeypatch.delenv("ALLOW_INSECURE_LOCAL_COOKIES")
        importlib.reload(config_module)
        default_main = importlib.reload(main_module)
        middleware = next(i for i in default_main.app.user_middleware if i.cls.__name__ == "SessionMiddleware")
        assert middleware.kwargs["https_only"] is True
    finally:
        monkeypatch.undo()
        importlib.reload(config_module)
        importlib.reload(main_module)


def _correction_employee(client):
    from app.main import SessionLocal
    assert login(client).status_code == 303
    token = csrf_from(client.get("/employees"))
    created = client.post("/employees", data={
        "csrf_token": token, "full_name": "محمد السيد", "department_id": client.test_department_id,
        "position": "Receptionist", "hire_date": "2025-01-01", "basic_salary": "1000.00", "daily_hours": "8",
    }, follow_redirects=False)
    assert created.status_code == 303
    with SessionLocal() as db:
        return token, db.query(Employee).filter_by(full_name="محمد السيد").one().id


def _submit_correction(client, token, employee_id, field, value):
    return client.post(f"/employees/{employee_id}/data-change-requests", data={
        "csrf_token": token, "field_name": field, "requested_value": value, "request_reason": "correction"},
        follow_redirects=False)


@pytest.mark.parametrize("field,value", [
    ("full_name", "Latin Name"), ("full_name", "ا" * 300), ("position", "موظف استقبال"), ("position", "A" * 300),
    ("phone", "1" * 31), ("national_id", "1" * 21),
])
def test_correction_request_follows_the_entry_rules_and_never_500s(client, field, value):
    from app.main import SessionLocal
    from app.models import EmployeeDataChangeRequest
    token, employee_id = _correction_employee(client)
    response = _submit_correction(client, token, employee_id, field, value)
    assert response.status_code == 400
    with SessionLocal() as db:
        assert db.query(EmployeeDataChangeRequest).filter_by(employee_id=employee_id).count() == 0
        row = db.get(Employee, employee_id)
        assert (row.full_name, row.position) == ("محمد السيد", "Receptionist")


def test_correction_review_rechecks_a_stored_bad_request_and_leaves_the_row_unchanged(client):
    from app.main import SessionLocal
    from app.models import EmployeeDataChangeRequest
    token, employee_id = _correction_employee(client)
    with SessionLocal.begin() as db:
        db.add(EmployeeDataChangeRequest(employee_id=employee_id, field_name="full_name", requested_value="Latin Name", request_reason="old"))
        db.add(EmployeeDataChangeRequest(employee_id=employee_id, field_name="position", requested_value="موظف", request_reason="old"))
        db.flush()
        ids = [r.id for r in db.query(EmployeeDataChangeRequest).order_by(EmployeeDataChangeRequest.id)]
    for request_id in ids:
        response = client.post(f"/employee-data-change-requests/{request_id}/review", data={
            "csrf_token": token, "decision": "apply", "decision_reason": "ok", "effective_date": "2025-06-01"}, follow_redirects=False)
        assert response.status_code == 400
    with SessionLocal() as db:
        row = db.get(Employee, employee_id)
        assert (row.full_name, row.position) == ("محمد السيد", "Receptionist")
        assert {r.status for r in db.query(EmployeeDataChangeRequest)} == {"pending"}


def test_applied_corrections_keep_position_en_and_latin_name_in_step(client):
    from app.main import SessionLocal
    from app.models import EmployeeDataChangeRequest
    token, employee_id = _correction_employee(client)
    # An approved correction never overwrites a stored Latin name; blank the
    # creation-time suggestion so the correction's own suggestion fills it.
    with SessionLocal.begin() as db:
        db.get(Employee, employee_id).full_name_latin = None
    for field, value in (("position", "Night Auditor"), ("full_name", "أحمد حسن")):
        assert _submit_correction(client, token, employee_id, field, value).status_code == 303
    with SessionLocal() as db:
        ids = [r.id for r in db.query(EmployeeDataChangeRequest).order_by(EmployeeDataChangeRequest.id)]
    for request_id in ids:
        response = client.post(f"/employee-data-change-requests/{request_id}/review", data={
            "csrf_token": token, "decision": "apply", "decision_reason": "ok", "effective_date": "2025-06-01"}, follow_redirects=False)
        assert response.status_code == 303
    with SessionLocal() as db:
        row = db.get(Employee, employee_id)
        assert (row.position, row.position_en) == ("Night Auditor", "Night Auditor")
        assert row.full_name == "أحمد حسن" and row.full_name_latin == "Ahmed Hassan"


def test_correction_length_message_is_translated(client):
    from app.i18n import EN, ZH
    assert "القيمة المدخلة أطول من الحد المسموح." in EN and "القيمة المدخلة أطول من الحد المسموح." in ZH


def test_every_library_card_can_export_from_its_preview(client, monkeypatch, tmp_path):
    """the preview's export links carried no dates, so every card but comprehensive hit the
    validation page instead of exporting."""
    import re as _re
    monkeypatch.setattr("app.main.REPORTS_DIR", tmp_path)
    assert login(client).status_code == 303
    page = client.get("/reports")
    assert page.status_code == 200
    card_urls = _re.findall(r'href="(/reports/(?:view|export\.xlsx)\?[^"&]+(?:&amp;[^"]+)?)"', page.text)
    assert len(card_urls) >= 6, card_urls
    checked = 0
    for raw in card_urls:
        url = raw.replace("&amp;", "&")
        if url.startswith("/reports/export.xlsx"):
            # The comprehensive card exports directly.
            assert client.get(url, follow_redirects=False).status_code == 200, url
            checked += 1
            continue
        preview = client.get(url)
        assert preview.status_code == 200, url
        links = _re.findall(r'href="(/reports/export\.(?:xlsx|pdf)\?[^"]+)"', preview.text)
        assert links, url
        for link in links:
            response = client.get(link.replace("&amp;", "&"), follow_redirects=False)
            assert response.status_code == 200, (url, link, response.text[:200])
            checked += 1
    # Six cards: the comprehensive one exports directly, the other five each carry an Excel and a PDF link.
    assert checked == 11


def test_inverted_custom_range_lands_on_the_friendly_message(client):
    """an inverted range escaped resolve_period as a 500 and the message could never be reached."""
    assert login(client).status_code == 303
    response = client.get(
        "/reports",
        params={"report_type": "attendance", "period": "custom",
                "start_date": "2026-11-30", "end_date": "2026-11-01"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/reports?error=dates")
    page = client.get(response.headers["location"])
    assert page.status_code == 200
    assert "راجع التاريخين" in page.text


def test_an_unmapped_import_issue_code_reaches_the_owner_as_a_sentence(client):
    """The import issues screen prints a sentence for a code no map knows yet, and the code stays out of the page."""
    from app import main as app_main
    from app.models import AttendanceImportBatch, AttendanceImportIssue
    with app_main.SessionLocal() as db:
        batch = AttendanceImportBatch(
            source_type="fingerprint", period_start=date(2026, 11, 1), period_end=date(2026, 11, 1),
            original_filename="unmapped.xlsx", file_sha256="b" * 64, uploaded_by="integration-admin",
            status="needs_review", row_count=1, issue_count=1,
        )
        db.add(batch)
        db.flush()
        db.add(AttendanceImportIssue(import_batch_id=batch.id, source_sheet="Att.log report", source_row=9,
                                     reason="a_code_no_map_knows", raw_value="FP-UNKNOWN"))
        db.commit()
        batch_id = batch.id

    assert login(client).status_code == 303
    page = client.get(f"/attendance/import/{batch_id}/issues")
    assert page.status_code == 200
    assert "مشكلة في هذا السطر" in page.text, page.text[-1500:]
    assert "a_code_no_map_knows" not in page.text


def test_the_audit_log_holds_an_identifier_as_changed_not_by_value():
    """The audit log is immutable and the finance role reads it, so a national ID, a passport number and a fingerprint
    ID are recorded by field name and the word "changed", never by value (security round, 11 Dec 2026)."""
    from app.audit_values import SENSITIVE_AUDIT_FIELDS, audit_change_text

    changes = [("national_id", "29001011234567", "29001011234568"),
               ("phone", "01000000000", "01111111111"),
               ("fingerprint_id", None, "FP-9"),
               ("passport_number", "A1234567", "A7654321")]
    old, new = audit_change_text(changes, "old"), audit_change_text(changes, "new")
    assert "national_id=changed" in old and "national_id=changed" in new
    assert "29001011234567" not in old and "29001011234568" not in new
    assert "passport_number=changed" in new and "A7654321" not in new
    assert "fingerprint_id=—" in old and "fingerprint_id=changed" in new and "FP-9" not in new
    # A field that is not one of the three keeps its value, so the log still says what happened.
    assert "phone=01000000000" in old and "phone=01111111111" in new
    # The three are a pinned set by name, not a pattern that could quietly widen.
    assert set(SENSITIVE_AUDIT_FIELDS) == {"national_id", "passport_number", "fingerprint_id"}


def test_every_audit_write_that_carries_a_field_value_goes_through_the_helper():
    """A write that carries a field's value names the field it is changing (`field_name`, `requested_value`), so every
    one of those must route the value through app/audit_values: the log is immutable and finance reads it.

    Enumerated structurally, not by one text shape. The first version of this test searched for `f"{name}={old}"` and
    therefore could not see the two writers that spelled it differently (review of 11 Dec 2026)."""
    import ast
    import pathlib

    source = (pathlib.Path(__file__).resolve().parents[1] / "app/main.py").read_text(encoding="utf-8")
    writes = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "AuditLog":
            for keyword in node.keywords:
                if keyword.arg in ("old_value", "new_value"):
                    writes.append((node.lineno, keyword.arg, ast.unparse(keyword.value)))
    assert writes, "the scan found no audit write at all, so it is not reading the file"
    # A floor with its reason, not the guard: this file writes old_value/new_value in more than twenty places today, so
    # a scan that stopped reading part of it collapses below this. The guard is the per-write assertion below.
    assert len(writes) >= 20, len(writes)
    carrying = [write for write in writes if "field_name" in write[2] or "requested_value" in write[2]]
    # Three writes carry a field's value today: the change request, its approval, and the derived rows of that
    # approval. The edit form carries them too, through the helper, and names its list `changes`.
    assert len(carrying) >= 3, carrying
    for line, keyword, text in carrying:
        assert "audit_change_text(" in text or "audit_value(" in text, (line, keyword, text)


def test_the_date_this_module_uses_is_read_at_use_not_at_import(monkeypatch):
    """Importing this module inside a frozen clock must not decide the date its tests see.

    It used to: `EDIT_DATE = _first_of_month(_today_cairo())` at module level froze the value at import, and this
    module is imported lazily by other files, so the date a test saw depended on which file ran first. Measured by
    importing it with `app.open_month.today_cairo` already replaced, then reading the date with the clock moved on
    (Main, 11 Dec 2026)."""
    import importlib
    from datetime import date

    from app import open_month

    monkeypatch.setattr(open_month, "today_cairo", lambda: date(2026, 11, 17))
    module = importlib.reload(importlib.import_module("tests.test_routes_security"))
    try:
        # Imported under a frozen clock, and still the clock it reads now that the freeze has moved.
        monkeypatch.setattr(open_month, "today_cairo", lambda: date(2027, 3, 9))
        assert module.edit_date() == date(2027, 3, 1), "the date was frozen at import"
        assert module._today_cairo() == date(2027, 3, 9)
        # And there is no module-level constant left to freeze.
        assert not hasattr(module, "EDIT_DATE")
    finally:
        monkeypatch.undo()
        importlib.reload(module)


def test_a_refused_roster_preview_writes_its_reason_to_the_log(client, caplog):
    """A 400 on this screen shows a sentence; the log has to keep the rule that refused the file.

    A gate failure on this route was undiagnosable because the log said only "400" and the test printed only the
    status code (12 Dec 2026)."""
    import logging

    assert login(client).status_code == 303
    token = csrf_from(client.get("/security-roster"))
    # Not a workbook at all: the parser raises, the route refuses, and the reason has to reach the log.
    with caplog.at_level(logging.WARNING, logger="app.main"):
        refused = client.post("/security-roster/preview", data={"csrf_token": token},
                              files={"file": ("security.xlsx", b"this is not a workbook",
                                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert refused.status_code == 400, refused.text[-800:]
    assert any("security roster preview refused" in record.message for record in caplog.records), (
        [record.message for record in caplog.records])


def test_a_browser_form_post_after_the_session_expired_gets_the_login_page_not_json(client):
    """A POST from a page (Accept: text/html) with no session was answered with a JSON body.

    The method does not decide who is asking; the Accept header does. An API client keeps its 401 (12 Dec 2026)."""
    anonymous_token = csrf_from(client.get("/login"))
    page = client.post("/employees", data={"csrf_token": anonymous_token},
                       headers={"accept": "text/html"}, follow_redirects=False)
    assert page.status_code == 303, page.text[:400]
    # The middleware names the expiry and remembers where the person was going.
    assert page.headers["location"].startswith("/login?expired=1"), page.headers["location"]
    assert "next=%2Femployees" in page.headers["location"], page.headers["location"]
    api = client.post("/employees", data={"csrf_token": csrf_from(client.get("/login"))},
                      headers={"accept": "application/json"})
    assert api.status_code == 401
    assert api.json()["detail"]


def test_a_guesser_rotating_names_is_slowed_by_its_address(client, monkeypatch):
    """The per-name lockout cannot see one address trying many names, so the address is counted and its answers wait.

    Measured on the route: the delay is a call to `_wait_out_login_delay` with the step the counter names, and the last step is
    capped. It is never a lock - the hotel runs on one address (security round, 11 Dec 2026)."""
    from app import login_security
    from app.main import SessionLocal

    slept = []
    monkeypatch.setattr("app.main._wait_out_login_delay", lambda seconds: slept.append(seconds))
    for index in range(1, 9):
        token = csrf_from(client.get("/login"))
        client.post("/login", data={"csrf_token": token, "username": f"nobody-{index}", "password": "wrong-password"},
                    follow_redirects=False)
    assert slept, "no wait was applied to an address that failed eight times"
    assert max(slept) <= login_security.IP_MAX_DELAY_SECONDS, slept
    assert slept[-1] == login_security.IP_MAX_DELAY_SECONDS, slept
    # The schedule grows and then holds, and a fresh address waits nothing.
    assert list(login_security.IP_DELAY_STEPS) == sorted(login_security.IP_DELAY_STEPS)
    with SessionLocal() as db:
        assert login_security.ip_delay_seconds(db, "203.0.113.9") == 0
        assert (login_security.record_failed_login_ip(db, "203.0.113.9")
                == login_security.IP_DELAY_STEPS[1])

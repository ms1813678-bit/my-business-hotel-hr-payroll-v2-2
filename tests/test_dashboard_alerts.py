"""Dashboard operational alerts: backup state and missing fingerprint IDs."""
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, AdvanceRequest, BackupRun, Department, Employee, SystemSetting
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Alerts-Test-Password-123!"
# Mo's own sentence for a stopped backup (WhatsApp 2026-11-29 18:25, option 3); the generic refusal sentence must
# never stand in for it (7 Dec 2026, item P).
STALE_BANNER = "آخر نسخة احتياطية ناجحة منذ"
GENERIC_REFUSAL = "تعذر إكمال العملية."


@pytest.fixture()
def client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_dashboard_alerts.db")
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with session_factory() as db:
        db.add(AdminAccount(username="alerts-admin", password_hash=hash_password(PASSWORD), active=True))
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
        data={"username": "alerts-admin", "password": PASSWORD, "csrf_token": csrf(page)},
        follow_redirects=False,
    )
    assert response.status_code == 303


def set_backup_root(client):
    with client.test_session_factory() as db:
        db.add(SystemSetting(key="backup_root", value="/tmp/backups", updated_by="test"))
        db.commit()


def add_employee(client, fingerprint=None, code="MY-0001"):
    with client.test_session_factory() as db:
        department = Department(name=f"قسم {code}", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(
            code=code, full_name="موظف تجريبي", department_id=department.id,
            position="موظف استقبال", hire_date=date(2026, 1, 1),
            basic_salary=Decimal("6000.00"), daily_hours=Decimal("8.00"),
            fingerprint_id=fingerprint, status="active",
        ))
        db.commit()


def test_missing_backup_root_alert(client):
    login(client)
    page = client.get("/")
    assert "لم يُحدَّد مجلد النسخ؛ ستُحفظ النسخ في المجلد الافتراضي على قرص الجهاز." in page.text


def test_no_successful_backup_alert(client):
    login(client)
    set_backup_root(client)
    page = client.get("/")
    assert "لا توجد نسخة احتياطية ناجحة بعد." in page.text
    assert "لم يتم ضبط موقع النسخ الاحتياطي" not in page.text


def test_stale_backup_alert_with_days(client):
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(
            backup_type="manual", status="success", initiated_by="test",
            created_at=datetime.now(timezone.utc) - timedelta(days=9),
        ))
        db.commit()
    page = client.get("/")
    assert "آخر نسخة احتياطية ناجحة منذ" in page.text
    assert "9" in page.text


def test_recent_backup_shows_the_days_line_and_no_warning(client):
    """Batch 47 item B (7 Dec 2026): the days line is always shown, the warning only once it is stale."""
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(backup_type="manual", status="success", initiated_by="test"))
        db.commit()
    page = client.get("/")
    assert "آخر نسخة احتياطية ناجحة منذ" in page.text
    assert GENERIC_REFUSAL not in page.text
    assert "يحتاج انتباهك" not in page.text


def test_stale_backup_shows_the_shared_warning_on_the_dashboard(client):
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(
            backup_type="manual", status="success", initiated_by="test",
            created_at=datetime.now(timezone.utc) - timedelta(days=4),
        ))
        db.commit()
    page = client.get("/")
    assert STALE_BANNER in page.text and GENERIC_REFUSAL not in page.text
    assert "آخر نسخة احتياطية ناجحة منذ" in page.text


def test_backup_page_shows_the_days_line_and_the_warning(client):
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(
            backup_type="manual", status="success", initiated_by="test",
            created_at=datetime.now(timezone.utc) - timedelta(days=5),
        ))
        db.commit()
    page = client.get("/settings/backup")
    assert "آخر نسخة احتياطية ناجحة منذ" in page.text
    assert STALE_BANNER in page.text and GENERIC_REFUSAL not in page.text


def test_backup_page_with_a_fresh_backup_shows_the_days_line_only(client):
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(backup_type="manual", status="success", initiated_by="test"))
        db.commit()
    page = client.get("/settings/backup")
    assert "آخر نسخة احتياطية ناجحة منذ" in page.text
    assert GENERIC_REFUSAL not in page.text


def test_failed_backup_alert(client):
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(
            backup_type="manual", status="failed", initiated_by="test",
            error_message="disk full",
        ))
        db.commit()
    page = client.get("/")
    assert "فشلت آخر محاولة نسخ احتياطي" in page.text


def test_missing_fingerprint_alert(client):
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(backup_type="manual", status="success", initiated_by="test"))
        db.commit()
    add_employee(client, fingerprint=None)
    page = client.get("/")
    assert "موظفون نشطون بدون رقم بصمة" in page.text
    add_employee(client, fingerprint=None, code="MY-0002")
    page = client.get("/")
    assert "موظفون نشطون بدون رقم بصمة: 2" in page.text


def test_employee_with_fingerprint_clears_alert(client):
    login(client)
    set_backup_root(client)
    with client.test_session_factory() as db:
        db.add(BackupRun(backup_type="manual", status="success", initiated_by="test"))
        db.commit()
    add_employee(client, fingerprint="FP-100")
    page = client.get("/")
    assert "موظفون نشطون بدون رقم بصمة" not in page.text
    assert "يحتاج انتباهك" not in page.text


def test_advances_card_counts_pending_only(client):
    """Decision 23: the dashboard card counts requests still waiting, not approved ones."""
    login(client)
    with client.test_session_factory() as db:
        department = Department(name="قسم الاستقبال", active=True)
        db.add(department)
        db.flush()
        employee = Employee(
            code="ADV-001", full_name="موظف اختبار", department_id=department.id, position="Reception",
            hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        for status in ("pending", "approved"):
            db.add(AdvanceRequest(
                employee_id=employee.id, advance_type="regular", amount=Decimal("100"),
                salary_basis=Decimal("5000"), request_date=date(2026, 11, 17),
                payroll_month=date(2026, 11, 1), status=status, reason="ظرف طارئ", created_by="admin",
            ))
        db.commit()
    page = client.get("/").text
    marker = "سلف قيد الإجراء"
    assert marker in page
    card = re.search(r"سلف قيد الإجراء</span>\s*<strong>([0-9]+)</strong>", page)
    assert card is not None
    assert card.group(1) == "1"


def test_interrupted_restore_shows_a_red_banner(client, tmp_path, monkeypatch):
    from app import backup_workflow
    marker = tmp_path / "var" / "RESTORE_IN_PROGRESS"
    monkeypatch.setattr(backup_workflow, "RESTORE_MARKER", marker)
    login(client)
    set_backup_root(client)
    page = client.get("/")
    assert "تعذرت الاستعادة" not in page.text
    backup_workflow.write_restore_marker("synthetic-archive.zip")
    page = client.get("/")
    assert "تعذرت الاستعادة" in page.text
    backup_workflow.clear_restore_marker()
    page = client.get("/")
    assert "تعذرت الاستعادة" not in page.text


def test_the_dashboard_says_when_the_hotel_folder_rule_is_not_met(client, monkeypatch):
    r"""Mo, 22 Nov 2026 19:27: C:\HotelHR holds program, database and backups. The warning is visible at startup,
    on the dashboard the administrator lands on, and it never stops the program."""
    monkeypatch.setattr("app.main.default_backup_root_fell_back", lambda: True)
    monkeypatch.setattr("app.main.database_outside_hotel_folder", lambda db: True)
    login(client)
    page = client.get("/")
    assert "C:\\HotelHR\\backups غير قابل للكتابة" in page.text
    assert "ليس داخل C:\\HotelHR" in page.text


def test_the_dashboard_is_silent_when_the_hotel_folder_rule_holds(client, monkeypatch):
    monkeypatch.setattr("app.main.default_backup_root_fell_back", lambda: False)
    monkeypatch.setattr("app.main.database_outside_hotel_folder", lambda db: False)
    login(client)
    page = client.get("/")
    assert "C:\\HotelHR\\backups غير قابل للكتابة" not in page.text
    assert "ليس داخل C:\\HotelHR" not in page.text

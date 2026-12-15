"""Approved payroll guards: absence/paid-leave conflict review + stale snapshot warning."""
import logging
import re
from datetime import date, datetime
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
    AttendanceImportBatch,
    AttendanceMonth,
    AuditLog,
    Department,
    Employee,
    EmployeeChange,
    EmployeeCodeCounter,
    EmployeeServicePeriod,
    LeaveRecord,
    LeaveType,
    PayrollItem,
    PayrollPayment,
    PayrollRun,
)
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PERIOD_START = date(2026, 10, 1)
PERIOD_END = date(2026, 10, 31)


@pytest.fixture()
def guard_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_payroll_guards.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add_all([
            AdminAccount(
                username="guard-admin",
                password_hash=hash_password("Guard-Test-Password-123!"),
                active=True,
            ),
            Department(name="Guard Test Department", active=True),
            EmployeeCodeCounter(id=1, last_number=0),
            LeaveType(code="ANNUAL", name_ar="سنوية", name_en="Annual", is_paid=True),
            LeaveType(code="UNPAID", name_ar="بدون أجر", name_en="Unpaid", is_paid=False),
        ])
        db.flush()
        employee = Employee(
            code="MY-TEST-GRD-0001",
            full_name="Synthetic Guard Employee",
            department_id=1,
            position="Test Position",
            hire_date=date(2026, 1, 1),
            status="active",
            basic_salary=Decimal("6000.00"),
            daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        db.add(EmployeeServicePeriod(
            employee_id=employee.id,
            start_date=date(2026, 1, 1),
            end_date=None,
            start_reason="Synthetic service period",
        ))
        program = AttendanceImportBatch(
            source_type="program_report",
            period_start=PERIOD_START, period_end=PERIOD_END,
            original_filename="synthetic-program.xlsx",
            file_sha256="a" * 64, uploaded_by="guard-admin",
            status="approved", row_count=1, issue_count=0,
        )
        fingerprint = AttendanceImportBatch(
            source_type="fingerprint",
            period_start=PERIOD_START, period_end=PERIOD_END,
            original_filename="synthetic-fingerprint.xlsx",
            file_sha256="b" * 64, uploaded_by="guard-admin",
            status="approved", row_count=1, issue_count=0,
        )
        db.add_all([program, fingerprint])
        db.flush()
        db.add(AttendanceMonth(
            period_start=PERIOD_START, period_end=PERIOD_END,
            program_import_batch_id=program.id,
            fingerprint_import_batch_id=fingerprint.id,
            status="approved", created_by="guard-admin",
            approved_by="guard-admin", approved_at=datetime.utcnow(),
            approval_reason="Synthetic approved attendance",
        ))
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
            "username": "guard-admin",
            "password": "Guard-Test-Password-123!",
            "csrf_token": csrf(page),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303


def create_run(client):
    token = csrf(client.get("/payroll"))
    response = client.post(
        "/payroll",
        data={"csrf_token": token, "year": 2026, "month": 10},
        follow_redirects=False,
    )
    assert response.status_code == 303
    with client.test_session_factory() as db:
        run = db.scalar(select(PayrollRun))
        item = db.scalar(select(PayrollItem))
        return run.id, item.id


def set_absence(client, item_id, days):
    page = client.get(f"/payroll/runs/{client.test_run_id}")
    token = csrf(page)
    response = client.post(
        f"/payroll/items/{item_id}/update",
        data={
            "csrf_token": token,
            "attendance_bonus": "0", "performance_bonus": "0", "occupancy_bonus": "0",
            "overtime_hours": "0", "other_bonus": "0", "absence_days": str(days),
            "lateness_deduction": "0", "insurance_share": "0", "taxes": "0",
            "other_deductions": "0", "note": "",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error" not in response.headers["location"]


def add_leave(client, leave_type_code, status):
    with client.test_session_factory() as db:
        leave_type = db.scalar(select(LeaveType).where(LeaveType.code == leave_type_code))
        db.add(LeaveRecord(
            employee_id=client.test_employee_id,
            leave_type_id=leave_type.id,
            start_date=date(2026, 10, 10), end_date=date(2026, 10, 12),
            calendar_days=3, charged_days=Decimal("3"),
            reason="Synthetic leave", status=status, created_by="guard-admin",
        ))
        db.commit()


def approve_run(client, run_id):
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    return client.post(
        f"/payroll/runs/{run_id}/approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )


def test_the_run_page_names_the_payslips_that_do_not_add_up_in_every_language(guard_client):
    """A payslip whose printed lines cannot reach its net is shown with the stored figures instead, so the run page has
    to say so. The reviewer emptied the mismatch list on 85e6fe9a and 67 tests stayed green, because the only test read
    the sentence builder and grepped the template for a variable name. This one walks the owner's path: the real run
    page, an item whose printed rows really cannot reach its net, and the marker read out of the returned HTML in all
    three languages.
    """
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)

    # Control: an item that adds up prints no marker, so the assertions below are about the broken item and not about
    # a string that is always in the template.
    client.cookies.set("my_hr_language", "ar")
    page = client.get(f"/payroll/runs/{run_id}")
    assert page.status_code == 200
    assert "data-payslip-mismatch" not in page.text

    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert item is not None
        # One whole pound more than the printed rows reach: the same break the printed payslip refuses.
        item.net_pay = Decimal(str(item.net_pay or 0)) + Decimal(1)
        db.commit()

    expected = {"ar": "لا تتجمع", "en": "do not add up", "zh": "无法核对一致"}
    for language, phrase in expected.items():
        client.cookies.set("my_hr_language", language)
        page = client.get(f"/payroll/runs/{run_id}")
        assert page.status_code == 200, language
        assert 'data-payslip-mismatch="true"' in page.text, language
        assert phrase in page.text, language
        assert "Synthetic Guard Employee" in page.text, language


def test_a_refused_register_approval_leaves_its_reason_in_the_log(guard_client, caplog):
    """The screen carries a short code and the redirect throws the exception away, so a refusal with no log line leaves
    no record of what refused (review, 11 Dec 2026). Posts to the route the button posts to: /register-approve, which
    is the one that had no log line. /approve is a different route with typed handlers."""
    from app.refusal_messages import owner_message

    client = guard_client
    login(client)
    run_id, _item_id = create_run(client)
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)

    with caplog.at_level(logging.WARNING):
        blocked = client.post(
            f"/payroll/runs/{run_id}/register-approve",
            data={"csrf_token": token},
            follow_redirects=False,
        )

    expected = owner_message(ValueError("Only the finance manager marks the register approved."))[0]
    assert blocked.status_code == 303
    assert blocked.headers["location"] == f"/payroll/runs/{run_id}?error={expected}", blocked.headers["location"]
    written = [record.getMessage() for record in caplog.records
               if "payroll register approval refused" in record.getMessage()]
    assert written, [record.getMessage() for record in caplog.records]
    assert str(run_id) in written[0]


def test_a_refused_payslip_receipt_leaves_its_reason_in_the_log(guard_client, caplog):
    """Same hole on the receipt route: the page shows a code, so the exception only survives in the log."""
    from app.refusal_messages import owner_message

    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)

    with caplog.at_level(logging.WARNING):
        response = client.post(
            f"/payroll/runs/{run_id}/items/{item_id}/payslip/record",
            data={"csrf_token": token, "method": "cash"},
            follow_redirects=False,
        )

    expected = owner_message(ValueError("The register is not approved yet."))[0]
    assert response.status_code == 303
    assert response.headers["location"] == f"/payroll/runs/{run_id}/items/{item_id}/payslip?error={expected}", response.headers["location"]
    written = [record.getMessage() for record in caplog.records
               if "payslip receipt refused" in record.getMessage()]
    assert written, [record.getMessage() for record in caplog.records]
    assert str(item_id) in written[0]


def test_absence_with_confirmed_paid_leave_blocks_approval_until_reviewed(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")

    blocked = approve_run(client, run_id)
    assert blocked.status_code == 303
    assert blocked.headers["location"].endswith("error=absence_leave_conflict")

    page = client.get(f"/payroll/runs/{run_id}")
    assert "احتمال تعارض يحتاج مراجعة" in page.text

    token = csrf(page)
    review = client.post(
        f"/payroll/items/{item_id}/absence-leave-review",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert review.status_code == 303
    assert "error" not in review.headers["location"]

    approved = approve_run(client, run_id)
    assert approved.status_code == 303
    assert approved.headers["location"].rstrip("/").endswith(str(run_id))
    with client.test_session_factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"


def test_absence_without_leave_approves_normally(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    approved = approve_run(client, run_id)
    assert "error" not in approved.headers["location"]


def test_unpaid_or_draft_leave_is_not_a_conflict(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "UNPAID", "confirmed")
    add_leave(client, "ANNUAL", "draft")
    approved = approve_run(client, run_id)
    assert "error" not in approved.headers["location"]


def test_editing_absence_days_resets_review(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    client.post(
        f"/payroll/items/{item_id}/absence-leave-review",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    set_absence(client, item_id, 2)
    blocked = approve_run(client, run_id)
    assert blocked.headers["location"].endswith("error=absence_leave_conflict")


def test_stale_snapshot_warning_after_post_draft_salary_change(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id

    page = client.get(f"/payroll/runs/{run_id}")
    assert "الكشف مبني على اللقطة القديمة" not in page.text

    with client.test_session_factory() as db:
        employee = db.get(Employee, client.test_employee_id)
        db.add(EmployeeChange(
            employee_id=employee.id,
            field_name="basic_salary",
            old_value="6000.00",
            new_value="6500.00",
            effective_date=date(2026, 10, 1),
            reason="Synthetic post-draft change",

        ))
        employee.basic_salary = Decimal("6500.00")
        db.commit()

    page = client.get(f"/payroll/runs/{run_id}")
    assert "الكشف مبني على اللقطة القديمة" in page.text
    assert "MY-TEST-GRD-0001" in page.text


def test_mid_period_compensation_change_flags_stale(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id

    with client.test_session_factory() as db:
        employee = db.get(Employee, client.test_employee_id)
        db.add(EmployeeChange(
            employee_id=employee.id,
            field_name="daily_hours",
            old_value="8",
            new_value="8",
            effective_date=date(2026, 10, 15),
            reason="Synthetic mid-period hours change",

        ))
        db.commit()

    page = client.get(f"/payroll/runs/{run_id}")
    assert "الكشف مبني على اللقطة القديمة" in page.text


def test_leave_added_after_review_invalidates_confirmation(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    client.post(
        f"/payroll/items/{item_id}/absence-leave-review",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    # A second confirmed paid leave appears after the review: confirmation stale.
    with client.test_session_factory() as db:
        leave_type = db.scalar(select(LeaveType).where(LeaveType.code == "ANNUAL"))
        db.add(LeaveRecord(
            employee_id=client.test_employee_id,
            leave_type_id=leave_type.id,
            start_date=date(2026, 10, 20), end_date=date(2026, 10, 21),
            calendar_days=2, charged_days=Decimal("2"),
            reason="Synthetic later leave", status="confirmed", created_by="guard-admin",
        ))
        db.commit()
    blocked = approve_run(client, run_id)
    assert blocked.headers["location"].endswith("error=absence_leave_conflict")


def test_leave_cancelled_after_review_invalidates_confirmation(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    client.post(
        f"/payroll/items/{item_id}/absence-leave-review",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    with client.test_session_factory() as db:
        leave = db.scalar(select(LeaveRecord))
        leave.status = "cancelled"
        db.commit()
    # Conflict is gone entirely: approval passes without any review requirement.
    approved = approve_run(client, run_id)
    assert "error" not in approved.headers["location"]


def test_leave_date_edit_same_id_invalidates_confirmation(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    client.post(
        f"/payroll/items/{item_id}/absence-leave-review",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    # Same leave row, still confirmed and still overlapping, dates edited.
    with client.test_session_factory() as db:
        leave = db.scalar(select(LeaveRecord))
        leave.start_date = date(2026, 10, 15)
        leave.end_date = date(2026, 10, 17)
        db.commit()
    blocked = approve_run(client, run_id)
    assert blocked.headers["location"].endswith("error=absence_leave_conflict")


def test_save_with_unchanged_absence_keeps_review(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    client.post(
        f"/payroll/items/{item_id}/absence-leave-review",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    # ordinary save with the same absence value must not reset the confirmation
    set_absence(client, item_id, 1)
    approved = approve_run(client, run_id)
    assert approved.status_code == 303
    assert approved.headers["location"].rstrip("/").endswith(str(run_id))
    with client.test_session_factory() as db:
        assert db.get(PayrollRun, run_id).status == "approved"


def test_review_form_carries_no_financial_inputs(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")
    page = client.get(f"/payroll/runs/{run_id}")
    match = re.search(
        r'<form[^>]*action="/payroll/items/\d+/absence-leave-review"[^>]*>(.*?)</form>',
        page.text,
        re.DOTALL,
    )
    assert match, "standalone review form missing from run page"
    inputs = re.findall(r'<input[^>]*name="([^"]+)"', match.group(1))
    assert inputs == ["csrf_token"]
    buttons = re.findall(r'<button[^>]*formaction=', match.group(1))
    assert not buttons


def save_item(client, item_id, **overrides):
    page = client.get(f"/payroll/runs/{client.test_run_id}")
    token = csrf(page)
    data = {
        "csrf_token": token,
        "attendance_bonus": "0", "performance_bonus": "0", "occupancy_bonus": "0",
        "overtime_hours": "0", "other_bonus": "0", "absence_days": "0",
        "lateness_deduction": "0", "insurance_share": "0", "taxes": "0",
        "other_deductions": "0", "note": "",
    }
    data.update({k: str(v) for k, v in overrides.items()})
    response = client.post(
        f"/payroll/items/{item_id}/update", data=data, follow_redirects=False
    )
    assert response.status_code == 303
    assert "error" not in response.headers["location"]


def test_missing_employee_alert_on_run_page(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    page = client.get(f"/payroll/runs/{run_id}")
    assert "غير مشمولين في هذا المسير" not in page.text

    with client.test_session_factory() as db:
        late_hire = Employee(
            code="MY-TEST-GRD-0002",
            full_name="Synthetic Late Hire",
            department_id=1,
            position="Test Position",
            hire_date=date(2026, 10, 5),
            status="active",
            basic_salary=Decimal("4000.00"),
            daily_hours=Decimal("8"),
        )
        db.add(late_hire)
        db.flush()
        db.add(EmployeeServicePeriod(
            employee_id=late_hire.id,
            start_date=date(2026, 10, 5),
            end_date=None,
            start_reason="Synthetic late hire",
        ))
        db.commit()

    page = client.get(f"/payroll/runs/{run_id}")
    assert "غير مشمولين في هذا المسير" in page.text
    assert "MY-TEST-GRD-0002" in page.text


def test_missing_employee_alert_names_them_in_the_page_language(guard_client):
    """The alert listed the raw Arabic name on the English and Chinese pages while the row beside it printed Latin."""
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    with client.test_session_factory() as db:
        late_hire = Employee(
            code="MY-TEST-GRD-0003",
            full_name="مظفر تجريبي",
            department_id=1,
            position="Test Position",
            hire_date=date(2026, 10, 5),
            status="active",
            basic_salary=Decimal("4000.00"),
            daily_hours=Decimal("8"),
        )
        db.add(late_hire)
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=late_hire.id, start_date=date(2026, 10, 5), end_date=None,
                                     start_reason="Synthetic late hire"))
        db.commit()

    client.cookies.set("my_hr_language", "en")
    english = client.get(f"/payroll/runs/{run_id}").text
    alert = next(line for line in english.splitlines() if "not included in this payroll run" in line)
    assert "MY-TEST-GRD-0003" in alert
    assert "مظفر" not in alert
    assert "Mazafar Tagariby" in alert

    client.cookies.set("my_hr_language", "ar")
    arabic = client.get(f"/payroll/runs/{run_id}").text
    assert "MY-TEST-GRD-0003 — مظفر تجريبي" in arabic


def test_unchanged_overtime_save_keeps_approval(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    # Historical monthly-only compatibility regression, not new daily workflow.
    with client.test_session_factory.begin() as db:
        db.get(PayrollRun,run_id).overtime_daily_required=False
    save_item(client, item_id, overtime_hours=2)
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    client.post(
        f"/payroll/items/{item_id}/overtime-approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    with client.test_session_factory() as db:
        assert db.get(PayrollItem, item_id).overtime_approved is True
    save_item(client, item_id, overtime_hours=2, other_bonus=50)
    with client.test_session_factory() as db:
        assert db.get(PayrollItem, item_id).overtime_approved is True


def test_changed_overtime_resets_approval(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    # Historical monthly-only compatibility regression, not new daily workflow.
    with client.test_session_factory.begin() as db:
        db.get(PayrollRun,run_id).overtime_daily_required=False
    save_item(client, item_id, overtime_hours=2)
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    client.post(
        f"/payroll/items/{item_id}/overtime-approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    save_item(client, item_id, overtime_hours=3)
    with client.test_session_factory() as db:
        assert db.get(PayrollItem, item_id).overtime_approved is False


def test_run_totals_rendered_on_page(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    save_item(client, item_id, other_bonus=100)
    page = client.get(f"/payroll/runs/{run_id}")
    assert "عدد الموظفين" in page.text
    assert "إجمالي الصافي" in page.text
    assert "إجمالي المتبقي" in page.text
    # single synthetic employee: 6000.00 net + 100.00 bonus. The page prints whole pounds (item 4, 11 Dec 2026),
    # so the total is 6,100 and never 6,100.00.
    assert "6,100" in page.text
    assert "6,100.00" not in page.text


def test_edit_rows_collapsed_and_conflict_row_stays_open(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    page = client.get(f"/payroll/runs/{run_id}")
    assert 'id="employee-search"' in page.text
    assert '<div class="payroll-edit-row" hidden>' in page.text
    assert '<div class="payroll-edit-row">' not in page.text

    set_absence(client, item_id, 1)
    add_leave(client, "ANNUAL", "confirmed")
    page = client.get(f"/payroll/runs/{run_id}")
    # a row with an unresolved absence/leave conflict stays expanded so the
    # review gate is never hidden behind a collapsed row
    assert '<div class="payroll-edit-row">' in page.text


def close_run(client, run_id):
    page = client.get(f"/payroll/runs/{run_id}")
    token = csrf(page)
    response = client.post(
        f"/payroll/runs/{run_id}/close",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error" not in response.headers["location"]


def pay(client, item_id, amount):
    page = client.get(f"/payroll/runs/{client.test_run_id}")
    token = csrf(page)
    response = client.post(
        f"/payroll/items/{item_id}/payments",
        data={
            "csrf_token": token,
            "amount": str(amount),
            "paid_date": "2026-10-31",
            "method": "cash",
            "reference": "synthetic-receipt",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error" not in response.headers["location"]


def correct_payment(client, payment_id, amount, reason="تصحيح مبلغ مسجل بالخطأ"):
    page = client.get(f"/payroll/runs/{client.test_run_id}")
    token = csrf(page)
    return client.post(
        f"/payroll/payments/{payment_id}/correct",
        data={"csrf_token": token, "corrected_amount": str(amount), "reason": reason},
        follow_redirects=False,
    )


def make_closed_run_with_payment(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    approved = approve_run(client, run_id)
    assert approved.status_code == 303
    close_run(client, run_id)
    pay(client, item_id, 3000)
    with client.test_session_factory() as db:
        payment = db.scalar(select(PayrollPayment))
        return client, run_id, item_id, payment.id


def test_payment_correction_supersedes_and_recomputes_totals(guard_client):
    client, run_id, item_id, payment_id = make_closed_run_with_payment(guard_client)
    response = correct_payment(client, payment_id, 2000)
    assert response.status_code == 303
    assert "error" not in response.headers["location"]
    with client.test_session_factory() as db:
        original = db.get(PayrollPayment, payment_id)
        correction = db.scalar(
            select(PayrollPayment).where(PayrollPayment.correction_of_id == payment_id)
        )
        assert original.superseded_by_payment_id == correction.id
        assert Decimal(correction.amount) == Decimal("2000.00")
        assert correction.correction_reason
        assert correction.method == original.method
        assert correction.paid_at == original.paid_at
        from app.payroll_workflow import payment_totals
        paid_total, due, status = payment_totals(db, db.get(PayrollItem, item_id))
        assert paid_total == Decimal("2000.00")
        assert due == Decimal("4000.00")
        assert status == "partially_paid"
        audits = db.scalars(
            select(AuditLog).where(AuditLog.action == "payroll_payment_corrected")
        ).all()
        assert len(audits) == 1
    page = client.get(f"/payroll/runs/{run_id}")
    assert "تم تصحيحها بالقيد رقم" in page.text
    assert "قيد تصحيح للدفعة رقم" in page.text


def test_superseded_payment_cannot_be_corrected_again(guard_client):
    client, run_id, item_id, payment_id = make_closed_run_with_payment(guard_client)
    correct_payment(client, payment_id, 2000)
    again = correct_payment(client, payment_id, 1500)
    assert again.headers["location"].endswith("error=payment_correction")
    with client.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment).where(PayrollPayment.correction_of_id == payment_id)).amount == Decimal("2000.00")
        assert db.scalar(select(PayrollPayment).where(PayrollPayment.superseded_by_payment_id.isnot(None))).id == payment_id


def test_correction_cannot_exceed_net(guard_client):
    client, run_id, item_id, payment_id = make_closed_run_with_payment(guard_client)
    response = correct_payment(client, payment_id, 7000)
    assert response.headers["location"].endswith("error=payment_correction")
    with client.test_session_factory() as db:
        assert db.get(PayrollPayment, payment_id).superseded_by_payment_id is None
        assert db.scalars(select(PayrollPayment)).all().__len__() == 1


def test_same_amount_correction_rejected(guard_client):
    client, run_id, item_id, payment_id = make_closed_run_with_payment(guard_client)
    response = correct_payment(client, payment_id, 3000)
    assert response.headers["location"].endswith("error=payment_correction")
    with client.test_session_factory() as db:
        assert db.get(PayrollPayment, payment_id).superseded_by_payment_id is None


def test_correction_rejects_out_of_range_amount(guard_client):
    client, run_id, item_id, payment_id = make_closed_run_with_payment(guard_client)
    for bad in ("1e999", "nan", "inf"):
        response = correct_payment(client, payment_id, bad)
        # Safe rejection either way: 422 at form parsing (nan/inf) or a clean
        # validation redirect (1e999) — never a 500 and never a partial write.
        assert response.status_code in (303, 422)
        if response.status_code == 303:
            assert "error=payment_correction" in response.headers["location"]
    with client.test_session_factory() as db:
        assert db.get(PayrollPayment, payment_id).superseded_by_payment_id is None
        assert len(db.scalars(select(PayrollPayment)).all()) == 1


def test_correction_requires_closed_run(guard_client):
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    with client.test_session_factory() as db:
        db.add(PayrollPayment(
            payroll_item_id=item_id, amount=Decimal("3000.00"),
            paid_at=datetime(2026, 10, 31, 12, 0), method="cash",
            created_by="guard-admin",
        ))
        db.commit()
        payment_id = db.scalar(select(PayrollPayment)).id
    response = correct_payment(client, payment_id, 2000)
    assert response.status_code == 303
    assert "error=payment_correction" in response.headers["location"]
    with client.test_session_factory() as db:
        assert db.get(PayrollPayment, payment_id).superseded_by_payment_id is None
        assert len(db.scalars(select(PayrollPayment)).all()) == 1


def test_corrected_payment_excluded_from_excel_and_ai_reports(guard_client, monkeypatch):
    from io import BytesIO

    from openpyxl import load_workbook

    import app.ai_hr_queries as queries
    from app.reports import build_hr_workbook

    client, run_id, item_id, payment_id = make_closed_run_with_payment(guard_client)
    response = correct_payment(client, payment_id, 2000)
    assert "error" not in response.headers["location"]

    with client.test_session_factory() as db:
        content = build_hr_workbook(db, PERIOD_START, PERIOD_END)
    workbook = load_workbook(BytesIO(content), data_only=True)
    try:
        sheet = workbook["Payroll"]
        headers = [cell.value for cell in sheet[4]]  # title block rows 1-3, header on row 4
        paid_col = headers.index("Paid") + 1
        assert sheet.cell(row=5, column=paid_col).value == 2000.0
    finally:
        workbook.close()

    monkeypatch.setattr(queries, "SessionLocal", client.test_session_factory)
    report = queries.build_payroll_report("رواتب شهر 2026-10")
    assert report["status"] == "closed"
    assert len(report["items"]) == 1
    assert report["items"][0]["paid"] == "2000.00"


def test_correction_route_cannot_create_first_payment(guard_client):
    client=guard_client
    login(client)
    run_id,item_id=create_run(client);client.test_run_id=run_id
    with client.test_session_factory() as db:
        run=db.get(PayrollRun,run_id);run.status='closed';run.overtime_daily_required=True
        item=db.get(PayrollItem,item_id);item.overtime_hours=2;item.overtime_amount=50
        db.commit()
    response=correct_payment(client,987654321,1)
    assert response.status_code==303 and response.headers["location"]=="/payroll?error=payment"
    with client.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment.id)) is None
    page=client.get(f'/payroll/runs/{run_id}')
    response=client.post(f'/payroll/items/{item_id}/payments',data={'csrf_token':csrf(page),'amount':'1','paid_date':'2026-10-31','method':'cash','reference':'Synthetic first payment bypass'},follow_redirects=False)
    assert response.status_code==303 and 'error' in response.headers['location']
    with client.test_session_factory() as db:
        assert db.scalar(select(PayrollPayment.id)) is None


def test_a_stored_half_pound_is_settled_by_the_printed_net(guard_client):
    """PS-2 (review of 9 Dec 2026), ruled the same day: a payment rule, not a migration.

    A run closed before 8 Dec 2026 can hold a net of 6,000.50 while the payslip prints 6,001. Payments are whole
    pounds, so the half pound could never be settled and the item stayed part-paid for ever. The printed net now
    settles a remainder of half a pound or less, and the difference goes to the audit log; nothing stored is rewritten.
    """
    from app.payroll_workflow import payment_totals

    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    approve_run(client, run_id)
    close_run(client, run_id)
    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        item.net_pay = Decimal("6000.50")          # the legacy stored figure, as a pre-8-Dec run can hold it
        db.commit()
    from datetime import date as _date

    from app.payroll_workflow import add_payroll_payment
    with client.test_session_factory.begin() as db:
        add_payroll_payment(db, db.get(PayrollItem, item_id), amount=Decimal("6001"), paid_date=_date.today(),
                            method="bank_transfer", reference="اختبار النص جنيه", actor="tester")
    with client.test_session_factory() as db:
        paid_total, due, status = payment_totals(db, db.get(PayrollItem, item_id))
        assert (paid_total, due, status) == (Decimal("6001.00"), Decimal("0.00"), "fully_paid")
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_payment_rounding_settled"))
        assert audit is not None and Decimal(audit.new_value) == Decimal("0.50")
        assert 'paid above it' in audit.reason
        assert Decimal(db.get(PayrollItem, item_id).net_pay) == Decimal("6000.50")   # stored money untouched


def test_the_closing_payment_that_leaves_half_a_pound_is_audited_too(guard_client):
    """PS-2 (review of 9 Dec 2026): the same settlement was audited when HR paid above the stored remainder and silent
    when the closing payment left the tolerance behind. A stored net of 6,000.50 paid as 6,000 closed the item and the
    half pound vanished with no row, so the reader a year later cannot account for it. Both directions write a row, and
    the sign says which way the half pound went: negative here, because the money was left unpaid."""
    from app.payroll_workflow import add_payroll_payment, payment_totals

    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    approve_run(client, run_id)
    close_run(client, run_id)
    with client.test_session_factory() as db:
        db.get(PayrollItem, item_id).net_pay = Decimal("6000.50")
        db.commit()
    from datetime import date as _date
    with client.test_session_factory.begin() as db:
        add_payroll_payment(db, db.get(PayrollItem, item_id), amount=Decimal("6000"), paid_date=_date.today(),
                            method="bank_transfer", reference="اختبار النص جنيه", actor="tester")
    with client.test_session_factory() as db:
        paid_total, due, status = payment_totals(db, db.get(PayrollItem, item_id))
        assert (paid_total, due, status) == (Decimal("6000.00"), Decimal("0.00"), "fully_paid")
        audit = db.scalar(select(AuditLog).where(AuditLog.action == "payroll_payment_rounding_settled"))
        assert audit is not None and Decimal(audit.new_value) == Decimal("-0.50")
        assert 'left unpaid' in audit.reason
        assert Decimal(db.get(PayrollItem, item_id).net_pay) == Decimal("6000.50")


def test_the_rounding_settlement_row_has_an_arabic_label_on_the_audit_page():
    """The settlement row printed its raw key next to a translated one, because it was missing from ACTION_LABELS
    (reviewer, 9 Dec 2026)."""
    from app.audit_display import ACTION_LABELS, reason_label

    assert ACTION_LABELS["payroll_payment_rounding_settled"] == "تسوية فرق تقريب في دفعة راتب"


def test_the_rounding_settlement_reason_says_which_way_the_money_went_in_the_page_language():
    """The reason printed as one English sentence on an Arabic page, so the audit page was not pure in its language and
    the row did not say whether the half pound was paid above or left unpaid (Muse's review of d8f8ab6,
    9 Dec 2026). The Arabic source is new wording and sits in the batch the owner reviews."""
    from app.audit_display import reason_label

    above = "printed net 6001 settled a stored remainder of 6000.50: 0.50 paid above it"
    below = "printed net 6001 settled a stored remainder of 6000.50: 0.50 left unpaid"
    assert reason_label("payroll_payment_rounding_settled", above, "ar") == (
        "صافي المطبوع 6001 سدّد باقيًا مخزّنًا قدره 6000.50: 0.50 دُفعت زيادة عليه")
    assert reason_label("payroll_payment_rounding_settled", below, "ar") == (
        "صافي المطبوع 6001 سدّد باقيًا مخزّنًا قدره 6000.50: 0.50 تُركت غير مدفوعة")
    assert reason_label("payroll_payment_rounding_settled", above, "en").startswith("Printed net 6001")
    assert reason_label("payroll_payment_rounding_settled", below, "zh") != below


def test_absence_is_charged_at_the_rate_in_force_on_each_absent_day():
    """Mo, WhatsApp 9 Dec 2026 14:50:40, answer 2: each absent day at the day's own rate, over the month's days.

    Measured case: 8000 raised to 6200 effective 16 December, 31 days, three absent days, two before the change
    and one after. Charging every day at one of the two rates is wrong whichever rate is picked.
    """
    from types import SimpleNamespace

    from app.payroll_math import absence_deduction, absence_deduction_for_days
    from app.payroll_workflow import _absence_rate_by_day

    changes = [SimpleNamespace(effective_date=date(2026, 12, 16), new_value="6200", id=1)]
    weights = {date(2026, 12, 2): 1, date(2026, 12, 9): 1, date(2026, 12, 20): 1}
    priced = _absence_rate_by_day(Decimal("8000"), changes, weights)

    assert priced == {date(2026, 12, 2): Decimal("8000"), date(2026, 12, 9): Decimal("8000"),
                      date(2026, 12, 20): Decimal("6200")}
    assert absence_deduction_for_days(priced, 31) == Decimal("716.13")
    # The two figures a single monthly rate produces, which this replaces.
    assert absence_deduction(Decimal("8000"), 2026, 12, Decimal("3")) == Decimal("774.19")
    assert absence_deduction(Decimal("6200"), 2026, 12, Decimal("3")) == Decimal("600.00")


def test_a_later_raise_does_not_move_the_absence_charge_of_a_closed_month():
    """The charge is defensible only if recomputing it later gives the printed figure.

    A raise entered after the month must not re-price it, which is why the per-day rates are what payroll has to
    keep, not the employee's current salary.
    """
    from types import SimpleNamespace

    from app.payroll_math import absence_deduction, absence_deduction_for_days
    from app.payroll_workflow import _absence_rate_by_day

    changes = [SimpleNamespace(effective_date=date(2026, 12, 16), new_value="6200", id=1),
               SimpleNamespace(effective_date=date(2027, 1, 1), new_value="9000", id=2)]
    weights = {date(2026, 12, 2): 1, date(2026, 12, 9): 1, date(2026, 12, 20): 1}
    priced = _absence_rate_by_day(Decimal("8000"), changes, weights)

    assert absence_deduction_for_days(priced, 31) == Decimal("716.13")
    # Priced from the employee's salary after the later raise the same month would print a different number.
    assert absence_deduction(Decimal("9000"), 2026, 12, Decimal("3")) != Decimal("716.13")


def test_the_recompute_reads_the_stored_day_rates(monkeypatch):
    """Once the day rates are stored, recomputing the item uses them, not one monthly salary."""
    from types import SimpleNamespace

    import app.payroll_workflow as workflow

    item = SimpleNamespace(id=7, absence_days=Decimal("3"), salary_basis=Decimal("8000"))
    run = SimpleNamespace(period_start=date(2026, 12, 1), status="draft")
    monkeypatch.setattr(workflow, "_stored_day_rates", lambda _item: {
        ("absence", date(2026, 12, 2)): SimpleNamespace(rate=Decimal("8000"), quantity=Decimal("1")),
        ("absence", date(2026, 12, 9)): SimpleNamespace(rate=Decimal("8000"), quantity=Decimal("1")),
        ("absence", date(2026, 12, 20)): SimpleNamespace(rate=Decimal("6200"), quantity=Decimal("1")),
    })

    assert workflow._absence_deduction_from_stored_rates(item, run) == Decimal("716.13")


def test_an_item_without_day_rates_keeps_its_single_rate_figure_while_open(monkeypatch):
    """A month built before the day rates existed keeps the figure it was printed with."""
    from types import SimpleNamespace

    import app.payroll_workflow as workflow

    item = SimpleNamespace(id=8, absence_days=Decimal("3"), salary_basis=Decimal("8000"))
    run = SimpleNamespace(period_start=date(2026, 10, 1), status="draft")
    monkeypatch.setattr(workflow, "_stored_day_rates", lambda _item: {})

    assert workflow._absence_deduction_from_stored_rates(item, run) == Decimal("774.19")


def test_a_closed_item_with_absence_and_no_day_rates_is_refused(monkeypatch):
    """Re-pricing a month that was printed is refused rather than silently producing a new figure."""
    from types import SimpleNamespace

    import pytest as _pytest

    import app.payroll_workflow as workflow

    item = SimpleNamespace(id=9, absence_days=Decimal("3"), salary_basis=Decimal("8000"))
    run = SimpleNamespace(period_start=date(2026, 12, 1), status="approved")
    monkeypatch.setattr(workflow, "_stored_day_rates", lambda _item: {})

    with _pytest.raises(ValueError, match="no stored day rates"):
        workflow._absence_deduction_from_stored_rates(item, run)


def _mark_register_approved(client, run_id):
    """The finance register approval the block reads; the approval flow itself is covered in tests/test_payroll_routes."""
    from datetime import datetime, timezone

    with client.test_session_factory() as db:
        run = db.get(PayrollRun, run_id)
        run.register_approved_at = datetime.now(timezone.utc)
        db.commit()


def test_the_register_block_dates_the_approval_and_not_a_payment(guard_client):
    """The block said "تم اعتماد الكشف وصرف الرواتب بتاريخ" while its own figures showed 0 paid and the whole net
    still due, and every line said «غير مدفوع» (11 Dec 2026). Approval is not payment."""
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    assert approve_run(client, run_id).status_code == 303
    _mark_register_approved(client, run_id)

    page = client.get(f"/payroll/runs/{run_id}").text
    assert "تم اعتماد الكشف بتاريخ" in page
    assert "صرف الرواتب" not in page
    assert "إجمالي المدفوع" in page and "إجمالي المتبقي" in page
    with client.test_session_factory() as db:
        net = Decimal(str(db.scalar(select(PayrollItem.net_pay).where(PayrollItem.id == item_id))))
    assert net > 0


def test_a_recorded_payment_is_what_dates_the_disbursement(guard_client):
    """Half the net paid says «صُرف جزء», the rest paid says «تم صرف الرواتب بالكامل», and neither is dated from
    the approval."""
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    assert approve_run(client, run_id).status_code == 303
    _mark_register_approved(client, run_id)
    close_run(client, run_id)
    with client.test_session_factory() as db:
        net = Decimal(str(db.scalar(select(PayrollItem.net_pay).where(PayrollItem.id == item_id))))

    pay(client, item_id, net / 2)
    page = client.get(f"/payroll/runs/{run_id}").text
    assert "صُرف جزء من الرواتب بتاريخ" in page
    assert "تم صرف الرواتب بالكامل بتاريخ" not in page

    pay(client, item_id, net / 2)
    page = client.get(f"/payroll/runs/{run_id}").text
    assert "تم صرف الرواتب بالكامل بتاريخ" in page
    assert "صُرف جزء من الرواتب بتاريخ" not in page


def test_the_approval_line_cannot_grow_the_words_of_a_payment_again():
    """A source guard, because the rendering tests above only cover the states they build."""
    from pathlib import Path

    source = Path(__file__).resolve().parents[1].joinpath("app/templates/payroll_run.html").read_text(encoding="utf-8")
    assert "تم اعتماد الكشف وصرف الرواتب" not in source
    from app import i18n

    assert "تم اعتماد الكشف وصرف الرواتب بتاريخ" not in i18n.EN
    assert "تم اعتماد الكشف وصرف الرواتب بتاريخ" not in i18n.ZH


def test_two_payslips_of_one_template_carry_one_footer_name(guard_client):
    """The footer name came from a hash of the concrete URL, so GRD-0001's payslip said "Abu Dalida" and GRD-0002's
    said "Abu Younes" on the same template (11 Dec 2026). The page's shape decides now, not the record."""
    import re

    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    client.test_run_id = run_id
    with client.test_session_factory() as db:
        first = db.get(PayrollItem, item_id)
        template = db.get(Employee, first.employee_id)
        second_employee = Employee(
            code="MY-TEST-GRD-0009", full_name="Synthetic Credit Two",
            department_id=template.department_id, position=template.position, hire_date=template.hire_date,
            status="active", basic_salary=template.basic_salary, daily_hours=template.daily_hours,
        )
        db.add(second_employee)
        db.flush()
        columns = {column.name: getattr(first, column.name)
                   for column in PayrollItem.__table__.columns
                   if column.name not in ("id", "employee_id", "employee_code_snapshot", "employee_name_snapshot")}
        second = PayrollItem(employee_id=second_employee.id, employee_code_snapshot="MY-TEST-GRD-0009",
                             employee_name_snapshot="Synthetic Credit Two", **columns)
        db.add(second)
        db.commit()
        second_id = second.id
    assert approve_run(client, run_id).status_code == 303
    _mark_register_approved(client, run_id)

    def credit(page):
        found = re.search(r"Developed by ([^<·]+) ·", page)
        assert found, page[:400]
        return found.group(1).strip()

    one = client.get(f"/payroll/runs/{run_id}/items/{item_id}/payslip").text
    two = client.get(f"/payroll/runs/{run_id}/items/{second_id}/payslip").text
    assert credit(one) == credit(two)
    # A refresh keeps it too, and the page still carries one of the two names Mo chose.
    assert credit(client.get(f"/payroll/runs/{run_id}/items/{item_id}/payslip").text) == credit(one)
    assert credit(one) in {"Abu Younes", "Abu Dalida"}


def test_the_credit_name_reads_the_route_template_before_the_path():
    """The source guard: a later edit must not put the concrete URL back in front of the page's shape."""
    import inspect

    from app import main

    assert main._CREDIT_NAMES == ("Abu Younes", "Abu Dalida")
    source = inspect.getsource(main._credit_name)
    assert '("route", None)' in source                       # the page's shape is what the name comes from
    assert source.index('("route", None)') < source.index('getattr(getattr(request, "url", None)')
    assert 'getattr(request, "scope", None)' in source       # a request without scope must not raise
    # Different page shapes still differ: Mo's decision that pages carry different names stays in force.
    names = {main._credit_name_for_path(path) for path in
             ("/payroll/runs/{run_id}", "/attendance", "/settings", "/reports")}
    assert names == {"Abu Younes", "Abu Dalida"}


def test_the_credit_name_survives_a_request_without_a_scope():
    """Twelve policy-refusal tests build a request from SimpleNamespace with no `scope`; reading it unguarded raised
    AttributeError in CI on 41c131b0 (11 Dec 2026). The name still comes from the page, the lookup just cannot break."""
    from types import SimpleNamespace

    from app.main import _credit_name

    request = SimpleNamespace(state=SimpleNamespace(), url=SimpleNamespace(path="/payroll/runs/7/items/3/payslip"))
    name = _credit_name(request)
    assert name in {"Abu Younes", "Abu Dalida"}
    assert _credit_name(request) == name                     # cached on request.state, so a refresh keeps it


# --- the payroll run screen and the debts screen: each refusal carries its own code -------------------------------



def _sentence(code, language):
    from app.i18n import EN, ZH
    from app.refusal_messages import SENTENCES
    arabic = SENTENCES[code]
    return {'ar': arabic, 'en': EN[arabic], 'zh': ZH[arabic]}[language]


def _run_page_prints(client, run_id, code):
    """Walk the page the owner lands on, in all three languages, and read the sentence out of the HTML."""
    for language in ('ar', 'en', 'zh'):
        client.cookies.set('my_hr_language', language)
        page = client.get(f'/payroll/runs/{run_id}?error={code}')
        assert page.status_code == 200, language
        assert _sentence(code, language) in page.text, (language, code)


def test_cancelling_a_deduction_without_a_reason_names_the_reason_on_the_run_page(guard_client):
    """?error=deduction was one dead word for three different refusals, and the page said "the operation could not be
    done". The route now sends the engine's own code and the page prints that code's sentence (review, 11 Dec 2026)."""
    from app.payroll_workflow import DEDUCTION_LINES

    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    page = client.get(f'/payroll/runs/{run_id}')
    token = csrf(page)
    kind = min(DEDUCTION_LINES)
    response = client.post(f'/payroll/items/{item_id}/deductions/{kind}/cancel',
                           data={'csrf_token': token, 'reason': ''}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/payroll/runs/{run_id}?error=deduction_reason', response.headers['location']
    _run_page_prints(client, run_id, 'deduction_reason')


def test_approving_overtime_that_needs_daily_review_names_that_rule_on_the_run_page(guard_client):
    """The same dead code put every overtime refusal behind one word. This run carries a daily overtime digest, so the
    engine's own refusal is the daily-review rule, and the page prints that rule's sentence, not "the operation could
    not be done". The hours refusal has its own code and its own sentence in the same table."""
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        item.overtime_hours = 0
        db.commit()
    token = csrf(client.get(f'/payroll/runs/{run_id}'))
    response = client.post(f'/payroll/items/{item_id}/overtime-approve', data={'csrf_token': token},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/payroll/runs/{run_id}?error=overtime_daily', response.headers['location']
    _run_page_prints(client, run_id, 'overtime_daily')


def test_reviewing_an_absence_conflict_that_is_not_there_says_so_instead_of_naming_deductions(guard_client):
    """"item" printed the sentence for editing an item: the owner pressed review and read a line about deductions."""
    client = guard_client
    login(client)
    run_id, item_id = create_run(client)
    token = csrf(client.get(f'/payroll/runs/{run_id}'))
    response = client.post(f'/payroll/items/{item_id}/absence-leave-review', data={'csrf_token': token},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == f'/payroll/runs/{run_id}?error=no_conflict', response.headers['location']
    _run_page_prints(client, run_id, 'no_conflict')


def test_reversing_a_payment_without_a_reason_does_not_print_the_recording_sentence(guard_client):
    """The debts page had no branch for "reverse", so it told the owner to check the amount and the method: the
    sentence for recording a payment, not for cancelling one (review, 11 Dec 2026)."""
    client = guard_client
    login(client)
    token = csrf(client.get('/employee-debts'))
    response = client.post('/employee-debts/payments/999/reverse', data={'csrf_token': token, 'reason': ''},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/employee-debts?error=reverse_reason', response.headers['location']
    recording = 'تعذر تسجيل السداد'
    for language in ('ar', 'en', 'zh'):
        client.cookies.set('my_hr_language', language)
        page = client.get('/employee-debts?error=reverse_reason')
        assert page.status_code == 200, language
        assert _sentence('reverse_reason', language) in page.text, language
        assert recording not in page.text, language


def test_every_error_code_the_run_page_handles_is_a_code_a_route_really_sends():
    """Two independent sources have to agree: the codes the run page has a branch for, and the codes the app really
    sends. register_approve was a branch no route ever sent - a sentence nobody could read, and a place the next reader
    would believe was wired (review, 11 Dec 2026). A test that pins that one name would stop it coming back and leave
    the next dead branch free to appear; this names the class."""
    import pathlib

    template = pathlib.Path('app/templates/payroll_run.html').read_text(encoding='utf-8')
    handled = set(re.findall(r'error == "([a-z_]+)"', template))
    # No minimum count here: a floor of 15 let four branches be deleted without a red test. The two directions are
    # set comparisons now - this test holds "every branch is sent", and
    # test_the_run_page_has_a_branch_for_every_code_a_route_sends_to_it holds "every sent code has a branch".

    sent = set()
    for path in pathlib.Path('app').rglob('*.py'):
        source = path.read_text(encoding='utf-8')
        sent |= set(re.findall(r'[?&]error=([a-z_]+)', source))
        sent |= set(re.findall(r'["\']error["\']\s*:\s*["\']([a-z_]+)["\']', source))
        sent |= set(re.findall(r'^\s*code = "([a-z_]+)"', source, re.M))
    assert sent, 'the scan found no code any route sends; the scan is broken, not the page'

    orphans = sorted(handled - sent)
    assert not orphans, ('these codes have a branch on the run page but no route sends them, so the branch is dead: '
                         + ', '.join(orphans))


# --- the payroll list screen: a missing item must not read as a missing run (reviewer, 11 Dec 2026) ---------------

RUN_SENTENCE = 'المسير المطلوب غير موجود'
ITEM_SENTENCE = 'بند الراتب المطلوب مش موجود'
PAYMENT_SENTENCE = 'تعذر تصحيح الدفعة'
GENERIC_SENTENCE = 'حدث خطأ غير متوقع'


def test_a_missing_payroll_item_says_the_item_is_missing_not_the_run(guard_client):
    """`?error=item` and `?error=payment` both printed the run sentence, because the list screen had no branch for
    either and its fallback was "the requested run does not exist". A clerk pressing an item that had gone read that
    the month itself was gone, and doubted the data (reviewer, 11 Dec 2026)."""
    client = guard_client
    login(client)
    create_run(client)
    token = csrf(client.get('/payroll'))

    response = client.post('/payroll/items/999999/deductions/advance/cancel',
                           data={'csrf_token': token, 'reason': 'سبب'}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/payroll?error=item', response.headers['location']

    expected = {'ar': ITEM_SENTENCE, 'en': 'payroll item you asked for', 'zh': '工资项目不在本批次中'}
    for language, phrase in expected.items():
        client.cookies.set('my_hr_language', language)
        page = client.get('/payroll?error=item')
        assert page.status_code == 200, language
        assert phrase in page.text, (language, 'the item sentence is missing')
        assert RUN_SENTENCE not in page.text, (language, 'the run sentence is printed for a missing item')


def test_a_missing_payment_says_the_item_is_missing_not_the_run(guard_client):
    """The correction route sends `?error=payment` when the payment is not there; the screen printed the run sentence."""
    client = guard_client
    login(client)
    create_run(client)
    token = csrf(client.get('/payroll'))

    response = client.post('/payroll/payments/999999/correct',
                           data={'csrf_token': token, 'corrected_amount': '100', 'reason': 'سبب'},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/payroll?error=payment', response.headers['location']

    expected = {'ar': PAYMENT_SENTENCE, 'en': 'The payment could not be corrected', 'zh': '无法更正该付款'}
    for language, phrase in expected.items():
        client.cookies.set('my_hr_language', language)
        page = client.get('/payroll?error=payment')
        assert page.status_code == 200, language
        assert phrase in page.text, (language, 'the payment sentence is missing')
        assert RUN_SENTENCE not in page.text, (language, 'the run sentence is printed for a missing payment')


def test_the_list_screen_fallback_is_neutral_for_a_code_nobody_wrote_a_sentence_for(guard_client):
    """The fallback is a safety net, not a sentence for a real refusal: an unknown code must not borrow the run
    sentence, which would tell the clerk the month is gone when it is not."""
    client = guard_client
    login(client)
    client.cookies.set('my_hr_language', 'ar')
    page = client.get('/payroll?error=failed')
    assert page.status_code == 200
    assert GENERIC_SENTENCE in page.text
    assert RUN_SENTENCE not in page.text


def test_the_run_page_prints_the_item_sentence_for_its_own_item_code():
    """`payroll_run.html` has a branch for `error == "item"` and no test rendered it: a branch nobody renders is a
    sentence nobody has read (reviewer, 11 Dec 2026). Rendered with the variables the GET route passes."""
    import types

    from app import main

    request = types.SimpleNamespace(state=types.SimpleNamespace(language='ar', admin_role='system_admin',
        restore_epoch=None), url=types.SimpleNamespace(path='/payroll/runs/1'), session={}, query_params={})
    html = main.templates.env.get_template('payroll_run.html').render(
        request=request, run=types.SimpleNamespace(id=1, status='draft', period_start=None, pay_date=None),
        items=[], summaries={}, financials={}, payments={}, payments_by_item={}, conflict_map={}, stale_codes=[],
        employee_names={}, employee_codes={}, totals=types.SimpleNamespace(count=0, gross=0, deductions=0, net=0,
        paid=0, due=0, gap=0, leave_cash=0), printed_lines={}, debt_item_ids=set(), carried_in_sources={},
        source_months={}, monthly_overtime_reason_needed=False, allowance_gap_names=[], missing_employees=[],
        lateness_uncharged=None, payslip_mismatch=None, deduction_cards=[], sim_fields=[], sim_field_labels={},
        sim_params={}, allowance_label='', simulation=None, simulation_error='', error='item', error_text='',
        blocker_message='', missing_departments=[], admin='a', csrf_token='t')
    assert 'تعذر تعديل بند الراتب' in html


def test_recording_a_payment_on_a_debt_that_is_not_there_names_the_debt(guard_client):
    """One code for every refusal on the debts screen printed the sentence for recording a payment, so a debt that was
    already paid, a bad method and a missing debt all read as "check the amount" (reviewer, 11 Dec 2026)."""
    client = guard_client
    login(client)
    token = csrf(client.get('/employee-debts'))

    response = client.post('/employee-debts/payments',
                           data={'csrf_token': token, 'debt_id': '999999', 'amount': '100', 'method': 'cash'},
                           follow_redirects=False)
    assert response.status_code == 303
    assert response.headers['location'] == '/employee-debts?error=debt_absent', response.headers['location']

    expected = {'ar': 'المديونية المطلوبة مش موجودة', 'en': 'The debt you asked for is not there',
                'zh': '该债务不存在'}
    for language, phrase in expected.items():
        client.cookies.set('my_hr_language', language)
        page = client.get('/employee-debts?error=debt_absent')
        assert page.status_code == 200, language
        assert phrase in page.text, (language, 'the debt sentence is missing')


def test_the_debts_screen_fallback_is_neutral_for_a_code_nobody_wrote_a_sentence_for(guard_client):
    client = guard_client
    login(client)
    client.cookies.set('my_hr_language', 'ar')
    page = client.get('/employee-debts?error=zzz_unknown')
    assert page.status_code == 200
    assert 'حدث خطأ غير متوقع' in page.text
    assert 'تعذر تسجيل السداد' not in page.text


def test_the_payslip_mismatch_warning_stands_above_the_approval_card_in_the_warning_colour():
    """Mo, 11 Dec 2026, option 2: the warning is about the approval, so it stands above the card, not inside it.

    It used to be a `payroll-card-extra` line at 0.85rem inside the approval block, which read as a grey note. The
    colours come from the palette (`--warning`, `--warning-soft`), not from new hex values.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    template = (root / "app" / "templates" / "payroll_run.html").read_text(encoding="utf-8")
    css = (root / "app" / "static" / "app.css").read_text(encoding="utf-8")
    marker = template.index("data-payslip-mismatch")
    card = template.index("مراحل اعتماد المسير")
    assert marker < card, "the payslip warning is back inside the approval card"
    warning_block = template[template.rindex("<div", 0, marker):template.index("{% endif %}", marker)]
    assert "payroll-card-extra" not in warning_block, "the small grey class is back on the warning"
    assert "alert-warning" in warning_block
    rule = css.split(".alert-warning {", 1)[1].split("}", 1)[0]
    assert "var(--warning" in rule and "var(--warning-soft" in rule, (
        "the warning banner stopped using the palette's warning colours")
    assert "font-size: 0.85rem" not in rule


def test_the_register_refusal_reads_in_every_language():
    """The refusal is written in Arabic and must reach an English or Chinese page in that language.

    The comment beside `PayrollRegisterNotReadable` claimed the opposite - that EN and ZH pages still showed the
    Arabic sentence - and sent a fixer to translate a message that was already translated (Muse, 11 Dec 2026).
    """
    from app.i18n import translate_text
    from app.payroll_register import PayrollRegisterNotReadable
    message = str(PayrollRegisterNotReadable(["Mona"]))
    assert re.search(r"[\u0600-\u06ff]", message), "the source sentence stopped being Arabic"
    for language, expected in (("en", "The payroll register does not match"),
                               ("zh", "工资明细表与这些项目的存储数据不一致")):
        shown = translate_text(message, language)
        assert not re.search(r"[\u0600-\u06ff]", shown), (language, shown)
        assert shown.startswith(expected), (language, shown[:80])
    assert translate_text(message, "ar") == message, "the Arabic page stopped showing the sentence itself"


def test_an_unknown_code_on_the_run_page_prints_the_neutral_sentence_in_every_language(guard_client):
    """The neutral line is where every unmapped code lands, so it is the line the owner reads when the app has nothing
    specific to say. The reviewer replaced it with ZZZ and 56 tests stayed green: nothing read the line itself
    (review, 11 Dec 2026)."""
    from app.i18n import EN, ZH

    client = guard_client
    login(client)
    run_id, _item_id = create_run(client)
    neutral = 'تعذر تنفيذ العملية.'
    for language, expected in (('ar', neutral), ('en', EN[neutral]), ('zh', ZH[neutral])):
        client.cookies.set('my_hr_language', language)
        page = client.get(f'/payroll/runs/{run_id}?error=zzz_not_a_real_code')
        assert page.status_code == 200, language
        assert expected in page.text, (language, 'the neutral sentence is not on the page')
        # The line is the sentence, not a code: the reader never sees the code the URL carried.
        assert 'zzz_not_a_real_code' not in page.text, language
    client.cookies.delete('my_hr_language')


def test_the_run_page_has_a_branch_for_every_code_a_route_sends_to_it():
    """The other direction of the same comparison: a code a route sends with no branch falls to the neutral line, so the
    owner reads "the operation could not be done" instead of what went wrong (review, 11 Dec 2026).

    Literal sends only. A route that sends `{code}` from an exception is covered by the test that drives that refusal,
    because no scan can enumerate the codes an exception may carry.
    """
    import pathlib

    template = pathlib.Path('app/templates/payroll_run.html').read_text(encoding='utf-8')
    handled = set(re.findall(r'error == "([a-z_]+)"', template))

    sent = set()
    for path in pathlib.Path('app').rglob('*.py'):
        source = path.read_text(encoding='utf-8')
        sent |= set(re.findall(r'/payroll/runs/\{run_id\}\?error=([a-z_]+)', source))
        sent |= set(re.findall(r'f"/payroll/runs/\{run_id\}\?error=([a-z_]+)', source))
        # A refusal that names its code at the raise is sent as `{code}`, so the literal scan above cannot see it.
        # Only codes that land on THIS page count here: PayrollCreateError is raised on the create route, whose codes
        # belong to payroll.html, and counting them here would demand a branch on the wrong page.
        if 'payroll/runs/' in source:
            sent |= set(re.findall(r'PayrollCreateError\(["\']([a-z_]+)["\']', source))
    assert sent, 'the scan found no literal code sent to the run page; the scan is broken, not the page'

    unhandled = sorted(sent - handled)
    assert not unhandled, ('these codes are sent to the run page with no branch for them, so the owner reads the '
                           'neutral sentence instead of the reason: ' + repr(unhandled))


def test_every_money_field_the_ceiling_checks_has_a_name_on_the_page():
    """The ceiling loop and the page's field names are two lists that have to stay the same list.

    A field added to the loop without a name prints its column name (housing_allowance) inside an Arabic sentence
    (review, 11 Dec 2026). This is not a current defect: it is the guard against the next field.
    """
    import pathlib
    import re as _re

    from app.payroll_blockers import _MONEY_FIELDS

    source = pathlib.Path('app/payroll_workflow.py').read_text(encoding='utf-8')
    block = source.split('for field in (', 1)[1].split('):', 1)[0]
    checked = set(_re.findall(r'"([a-z_]+)"', block))
    assert checked, 'the ceiling loop has no field names; the scan is broken, not the page'

    assert set(_MONEY_FIELDS) == checked, (
        'the ceiling checks one list of fields and the page names another; missing a name: '
        + repr(sorted(checked - set(_MONEY_FIELDS))) + '; named but never checked: '
        + repr(sorted(set(_MONEY_FIELDS) - checked)))
    for field, names in _MONEY_FIELDS.items():
        assert set(names) == {'ar', 'en', 'zh'}, (field, sorted(names))
        for language, name in names.items():
            assert name.strip(), (field, language)

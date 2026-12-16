"""Administrator-only payroll run, approval, close, and payment acceptance tests."""
import re
from datetime import date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import (
    AdvanceInstallment,
    AdvanceRequest,
    AdminAccount,
    AttendanceDailyRecord,
    AttendanceImportBatch,
    AttendanceMonth,
    AuditLog,
    Department,
    Employee,
    EmployeeChange,
    EmployeeCodeCounter,
    EmployeeServicePeriod,
    PayrollItem,
    PayrollPayment,
    PayrollRun,
    StaffAction,
)
from app.security import hash_password
from tests.shared_test_db import file_backed_engine


@pytest.fixture()
def payroll_client(monkeypatch, tmp_path):
    # A file per test: the application's own threads share this factory, and a rollback in one of them used to
    # wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "payroll.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    period_start = date(2026, 10, 1)
    period_end = date(2026, 10, 31)
    with factory() as db:
        admin = AdminAccount(
            username="payroll-admin",
            password_hash=hash_password("Payroll-Test-Password-123!"),
            active=True,
        )
        department = Department(name="Payroll Test Department", active=True)
        db.add_all([admin, department, EmployeeCodeCounter(id=1, last_number=0)])
        db.flush()
        employee = Employee(
            code="MY-TEST-PAY-0001",
            full_name="Synthetic Payroll Employee",
            department_id=department.id,
            position="Test Position",
            hire_date=date(2026, 10, 1),
            status="active",
            basic_salary=Decimal("9000.00"),
            daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        employee_id = employee.id
        db.add(EmployeeServicePeriod(
            employee_id=employee_id,
            start_date=period_start,
            end_date=None,
            start_reason="Synthetic test service period",
        ))
        program = AttendanceImportBatch(
            source_type="program_report",
            period_start=period_start,
            period_end=period_end,
            original_filename="synthetic-program.xlsx",
            file_sha256="a" * 64,
            uploaded_by="payroll-admin",
            status="approved",
            row_count=1,
            issue_count=0,
        )
        fingerprint = AttendanceImportBatch(
            source_type="fingerprint",
            period_start=period_start,
            period_end=period_end,
            original_filename="synthetic-fingerprint.xlsx",
            file_sha256="b" * 64,
            uploaded_by="payroll-admin",
            status="approved",
            row_count=1,
            issue_count=0,
        )
        db.add_all([program, fingerprint])
        db.flush()
        month = AttendanceMonth(
            period_start=period_start,
            period_end=period_end,
            program_import_batch_id=program.id,
            fingerprint_import_batch_id=fingerprint.id,
            status="approved",
            created_by="payroll-admin",
            approved_by="payroll-admin",
            approved_at=datetime.utcnow(),
            approval_reason="Synthetic approved attendance",
        )
        db.add(month)
        db.add(AttendanceDailyRecord(schedule_source="schedule", 
            employee_id=employee_id,
            work_date=date(2026, 10, 5),
            scheduled_start_at=datetime(2026, 10, 5, 9, 0),
            scheduled_end_at=datetime(2026, 10, 5, 17, 0),
            approved_clock_in=datetime(2026, 10, 5, 9, 30),
            approved_clock_out=datetime(2026, 10, 5, 16, 45),
            manual_clock_in=datetime(2026, 10, 5, 9, 30),
            manual_clock_out=datetime(2026, 10, 5, 16, 45),
            manual_entry_reason="Synthetic manual HR correction",
            manual_entered_by="payroll-admin",
            manual_entered_at=datetime.utcnow(),
            status="approved",
            approved_by="payroll-admin",
            approved_at=datetime.utcnow(),
        ))
        db.add(AdvanceRequest(
            employee_id=employee_id,
            request_date=date(2026, 9, 16),
            payroll_month=period_start,
            amount=Decimal("500.00"),
            salary_basis=Decimal("9000.00"),
            reason="Synthetic advance",
            status="paid",
            created_by="payroll-admin",
            paid_by="payroll-admin",
            paid_at=datetime.utcnow(),
        ))
        db.flush()
        advance = db.scalar(select(AdvanceRequest).where(AdvanceRequest.employee_id == employee_id))
        db.add(AdvanceInstallment(
            advance_request_id=advance.id,
            installment_number=1,
            amount=Decimal("500.00"),
            payroll_month=period_start,
            scheduled_payment_date=date(2026, 11, 5),
            status="scheduled",
            created_at=datetime.utcnow(),
        ))
        db.add_all([
            StaffAction(
                employee_id=employee_id,
                kind="reward",
                category="financial_reward",
                title="Synthetic financial reward",
                is_financial=True,
                amount=Decimal("100.00"),
                payroll_month=period_start,
                reason="Synthetic reward",
                status="approved",
                created_by="payroll-admin",
                approved_by="payroll-admin",
                approved_at=datetime.utcnow(),
                acknowledgement_status="pending",
            ),
            StaffAction(
                employee_id=employee_id,
                kind="sanction",
                category="salary_deduction",
                title="Synthetic salary sanction",
                is_financial=True,
                amount=Decimal("50.00"),
                payroll_month=period_start,
                reason="Synthetic sanction",
                status="approved",
                created_by="payroll-admin",
                approved_by="payroll-admin",
                approved_at=datetime.utcnow(),
                acknowledgement_status="pending",
            ),
        ])
        db.commit()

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
            "username": "payroll-admin",
            "password": "Payroll-Test-Password-123!",
            "csrf_token": csrf(page),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_the_payroll_page_prints_a_midmonth_hours_refusal_in_the_page_language(payroll_client):
    """The page prints the sentence the code carries, so a code the template never listed still reaches the manager."""
    client = payroll_client
    login(client)
    response = client.get("/payroll", params={"error": "midmonth_hours", "employee": "Synthetic Payroll Employee",
                                              "emp_code": "MY-TEST-PAY-0001", "date": "15/10/2026"})
    assert response.status_code == 200
    assert "تغيير في ساعات العمل اليومية" in response.text
    assert "تعذر إكمال العملية" not in response.text      # not the generic unexpected-error sentence


def create_test_payroll_run(client):
    """Create the approved-attendance payroll fixture used by route tests."""
    token = csrf(client.get("/payroll"))
    response = client.post(
        "/payroll",
        data={"csrf_token": token, "year": "2026", "month": "10"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    return int(response.headers["location"].rsplit("/", 1)[1])


def test_payroll_uses_compensation_effective_at_month_start(payroll_client):
    client = payroll_client
    login(client)
    with client.test_session_factory.begin() as db:
        employee = db.get(Employee, client.test_employee_id)
        employee.basic_salary = Decimal("12000.00")
        employee.daily_hours = Decimal("10.00")
        db.add_all([
            EmployeeChange(
                employee_id=employee.id, field_name="basic_salary",
                old_value="9000.00", new_value="12000.00",
                effective_date=date(2026, 11, 1), reason="Future-effective salary update",
            ),
            EmployeeChange(
                employee_id=employee.id, field_name="daily_hours",
                old_value="8.00", new_value="10.00",
                effective_date=date(2026, 11, 1), reason="Future-effective hours update",
            ),
        ])

    run_id = create_test_payroll_run(client)
    with client.test_session_factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert item.salary_basis == Decimal("9000.00")
        assert item.daily_hours == Decimal("8.00")
        assert item.base_salary == Decimal("9000.00")
        assert item.lateness_deduction == Decimal("28.13")


def test_payroll_blocks_mid_month_hours_change_until_policy_is_defined(payroll_client):
    client = payroll_client
    login(client)
    with client.test_session_factory.begin() as db:
        employee = db.get(Employee, client.test_employee_id)
        employee.daily_hours = Decimal("9")
        db.add(EmployeeChange(
            employee_id=employee.id, field_name="daily_hours",
            old_value="8", new_value="9",
            effective_date=date(2026, 10, 16),
            reason="Mid-month hours change has no recorded policy",
        ))

    token = csrf(client.get("/payroll"))
    response = client.post(
        "/payroll",
        data={"csrf_token": token, "year": "2026", "month": "10"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    # The refusal carries its own reason code and the facts its sentence prints (reviewer3 PAYROLL-2, 7 Dec 2026).
    # This test used to pin the generic "error=create", which told HR the attendance was not approved or the month
    # already existed. The refusal itself is unchanged: no run is created.
    location = response.headers["location"]
    assert "error=midmonth_hours" in location
    assert "emp_code=MY-TEST-PAY-0001" in location and "date=16%2F10%2F2026" in location
    page = client.get(location)
    assert "MY-TEST-PAY-0001" in page.text
    assert "لا يمكن إنشاء مسير الرواتب" in page.text or "cannot be created" in page.text
    with client.test_session_factory() as db:
        assert db.scalars(select(PayrollRun)).all() == []



# The refusal sentence is built in the route and printed by the page (reviewer3 PAYROLL-2, 7 Dec 2026). The redirect
# carrying the code is not enough on its own: without this test the page could print an empty notice and the suite
# would still pass.
MIDMONTH_REFUSAL_TEXT = {
    "ar": ("لا يمكن إنشاء مسير الرواتب", "ساعات العمل اليومية ساري"),
    "en": ("The payroll run cannot be created", "daily-hours change effective"),
    "zh": ("无法创建工资批次", "每日工时变更自"),
}


def test_midmonth_hours_refusal_prints_the_employee_code_and_date_in_every_language(payroll_client):
    client = payroll_client
    login(client)
    with client.test_session_factory.begin() as db:
        employee = db.get(Employee, client.test_employee_id)
        employee.daily_hours = Decimal("9")
        db.add(EmployeeChange(
            employee_id=employee.id, field_name="daily_hours",
            old_value="8", new_value="9",
            effective_date=date(2026, 10, 16),
            reason="Mid-month hours change has no recorded policy",
        ))

    token = csrf(client.get("/payroll"))
    response = client.post(
        "/payroll",
        data={"csrf_token": token, "year": "2026", "month": "10"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    location = response.headers["location"]
    assert "error=midmonth_hours" in location

    printed = {}
    for language, (opening, detail) in MIDMONTH_REFUSAL_TEXT.items():
        client.cookies.set("my_hr_language", language)
        page = client.get(location)
        assert page.status_code == 200, language
        printed[language] = page.text
        for fact in ("Synthetic Payroll Employee", "MY-TEST-PAY-0001", "16/10/2026"):
            assert fact in page.text, (language, fact)
        assert opening in page.text, language
        assert detail in page.text, language
        assert "{employee}" not in page.text and "{emp_code}" not in page.text and "{date}" not in page.text

    # One language per page: the other sentences are absent, not merely hidden.
    assert MIDMONTH_REFUSAL_TEXT["en"][0] not in printed["ar"]
    assert MIDMONTH_REFUSAL_TEXT["ar"][0] not in printed["en"]
    assert MIDMONTH_REFUSAL_TEXT["zh"][0] not in printed["en"]
    assert MIDMONTH_REFUSAL_TEXT["en"][0] not in printed["zh"]

    client.cookies.set("my_hr_language", "ar")
    with client.test_session_factory() as db:
        assert db.scalars(select(PayrollRun)).all() == []


def test_overtime_requires_explicit_approval(payroll_client):
    client = payroll_client
    login(client)
    run_id = create_test_payroll_run(client)
    with client.test_session_factory() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert item is not None
        item_id = item.id
        item.overtime_hours = Decimal("4.00")
        item.overtime_approved = False
        db.commit()

    # Historical monthly-only path regression. New-run daily requirement is
    # separately exercised by actual migrated PG daily route/lifecycle tests.
    with client.test_session_factory.begin() as db:
        db.get(PayrollRun,run_id).overtime_daily_required=False

    response = client.post(
        f"/payroll/items/{item_id}/update",
        data={"csrf_token": csrf(client.get(f"/payroll/runs/{run_id}")),
              "overtime_hours": "4.00"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert item.overtime_approved is False
        assert item.overtime_amount == Decimal("0.00")

    response = client.post(
        f"/payroll/items/{item_id}/overtime-approve",
        data={"csrf_token": csrf(client.get(f"/payroll/runs/{run_id}"))},
        follow_redirects=False,
    )
    assert response.status_code == 303

    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert item.overtime_approved is True
        assert item.overtime_amount > Decimal("0.00")

def test_payroll_run_calculates_and_closes_once_then_tracks_partial_payment(payroll_client):
    client = payroll_client
    assert client.get("/payroll").status_code == 401
    login(client)
    token = csrf(client.get("/payroll"))

    created = client.post(
        "/payroll",
        data={"csrf_token": token, "year": "2026", "month": "10"},
        follow_redirects=False,
    )
    assert created.status_code == 303
    assert created.headers["location"].startswith("/payroll/runs/")
    run_id = int(created.headers["location"].rsplit("/", 1)[1])

    with client.test_session_factory() as db:
        run = db.get(PayrollRun, run_id)
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        item_id = item.id
        assert run.pay_date == date(2026, 11, 5)
        assert run.status == "draft"
        assert item.employee_code_snapshot == "MY-TEST-PAY-0001"
        assert item.employee_name_snapshot == "Synthetic Payroll Employee"
        assert item.department_name_snapshot == "Payroll Test Department"
        assert item.position_snapshot == "Test Position"
        assert item.salary_basis == Decimal("9000.00")
        assert item.base_salary == Decimal("9000.00")
        assert item.late_minutes == 30
        assert item.early_minutes == 15
        # 30 late + 15 early minutes, deducted in full (2 Dec 2026 rules):
        # 45 minutes × (9000 / (8 × 30) / 60) = 28.125 -> 28.13.
        assert item.lateness_deduction == Decimal("28.13")
        assert item.advance_deduction == Decimal("500.00")
        assert item.staff_reward_amount == Decimal("100.00")
        assert item.staff_sanction_amount == Decimal("50.00")

    # A financial entry approved in the open month after the draft was created is brought into the draft
    # when the run is approved (Mo, 28 Nov 2026 10:46:41, option 1), so it is never stranded.
    with client.test_session_factory() as db:
        db.add(AdvanceRequest(
            employee_id=client.test_employee_id,
            request_date=date(2026, 9, 17),
            payroll_month=date(2026, 10, 1),
            amount=Decimal("200.00"),
            salary_basis=Decimal("9000.00"),
            reason="Synthetic late-paid advance",
            status="paid",
            created_by="payroll-admin",
            paid_by="payroll-admin",
            paid_at=datetime.utcnow(),
        ))
        db.add(StaffAction(
            employee_id=client.test_employee_id,
            kind="reward",
            category="financial_reward",
            title="Late-added reward",
            is_financial=True,
            amount=Decimal("20.00"),
            payroll_month=date(2026, 10, 1),
            reason="Created after payroll snapshot",
            status="approved",
            created_by="payroll-admin",
            approved_by="payroll-admin",
            approved_at=datetime.utcnow(),
            acknowledgement_status="pending",
        ))
        db.commit()

    # Keep this historical monthly-only calculation/payment regression.
    # New payroll runs require source-bound daily review in the new PG suite.
    with client.test_session_factory.begin() as db:
        db.get(PayrollRun,run_id).overtime_daily_required=False

    updated = client.post(
        f"/payroll/items/{item_id}/update",
        data={
            "csrf_token": token,
            "attendance_bonus": "100",
            "performance_bonus": "200",
            "occupancy_bonus": "50",
            "overtime_hours": "2",
            "other_bonus": "25",
            "absence_days": "1",
            "lateness_deduction": "18.75",
            "insurance_share": "200",
            "taxes": "50",
            "other_deductions": "10",
            "note": "Synthetic payroll review",
        },
        follow_redirects=False,
    )
    assert updated.status_code == 303

    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert item.overtime_amount == Decimal("0.00")
        assert item.absence_deduction == Decimal("290.32")
        assert item.net_pay == Decimal("8356.00")

    approved_overtime = client.post(
        f"/payroll/items/{item_id}/overtime-approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert approved_overtime.status_code == 303

    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        assert item.overtime_approved is True
        assert item.overtime_amount == Decimal("75.00")  # basic only 9000/30/8*2 (Mo 9:06:51 AM 29 Nov 2026)
        assert item.net_pay == Decimal("8431.00")   # stored in whole pounds

    approved = client.post(
        f"/payroll/runs/{run_id}/approve",
        # Two monthly overtime hours against no recorded attendance surplus need a written reason before approval
        # (question 14, 8 Dec 2026). The gate is right; this test predates it.
        data={"csrf_token": token, "reason": "synthetic: 2 monthly overtime hours approved in writing"},
        follow_redirects=False,
    )
    assert approved.status_code == 303
    closed = client.post(
        f"/payroll/runs/{run_id}/close",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert closed.status_code == 303

    with client.test_session_factory() as db:
        run = db.get(PayrollRun, run_id)
        advances = db.scalars(select(AdvanceRequest).order_by(AdvanceRequest.id)).all()
        actions = db.scalars(select(StaffAction).order_by(StaffAction.id)).all()
        assert run.status == "closed"
        assert advances[0].status == "deducted"
        assert advances[0].payroll_run_id == run_id
        installment = db.scalar(
            select(AdvanceInstallment).where(
                AdvanceInstallment.advance_request_id == advances[0].id
            )
        )
        assert installment.status == "applied"
        assert installment.applied_payroll_run_id == run_id
        assert advances[1].status == "paid"
        assert advances[1].payroll_run_id is None
        assert all(action.payroll_run_id == run_id for action in actions[:2])
        assert all(action.payroll_applied_at is not None for action in actions[:2])
        assert actions[2].payroll_run_id == run_id
        assert actions[2].payroll_applied_at is not None
        assert db.scalar(select(PayrollItem.net_pay)) == Decimal("8451.00")  # 8431.00 + the late 20.00 reward

    partial = client.post(
        f"/payroll/items/{item_id}/payments",
        data={
            "csrf_token": token,
            "amount": "4000",
            "paid_date": "2026-11-05",
            "method": "cash",
            "reference": "Synthetic cash voucher",
        },
        follow_redirects=False,
    )
    assert partial.status_code == 303

    overpayment = client.post(
        f"/payroll/items/{item_id}/payments",
        data={
            "csrf_token": token,
            "amount": "5000",
            "paid_date": "2026-11-06",
            "method": "bank_transfer",
            "reference": "Synthetic overpayment",
        },
        follow_redirects=False,
    )
    assert overpayment.status_code == 303
    assert "error=payment" in overpayment.headers["location"]

    final_payment = client.post(
        f"/payroll/items/{item_id}/payments",
        data={
            "csrf_token": token,
            "amount": "4451",
            "paid_date": "2026-11-06",
            "method": "bank_transfer",
            "reference": "Synthetic final transfer",
        },
        follow_redirects=False,
    )
    assert final_payment.status_code == 303

    with client.test_session_factory() as db:
        item = db.get(PayrollItem, item_id)
        payments = db.scalars(select(PayrollPayment)).all()
        assert len(payments) == 2
        assert sum((p.amount for p in payments), Decimal("0.00")) == Decimal("8451.00")

    from app.payroll_workflow import reopen_payroll_run  # internal helper only; the route and button are gone
    with client.test_session_factory.begin() as db:
        reopen_payroll_run(db, db.get(PayrollRun, run_id), "synthetic", "Synthetic correction review")

    with client.test_session_factory() as db:
        installment = db.scalar(select(AdvanceInstallment).where(AdvanceInstallment.advance_request_id == advances[0].id))
        # 9 Dec 2026: a reopen releases the installment back to the schedule, so the close can collect it.
        assert installment.status == "scheduled"
        assert installment.applied_payroll_run_id is None
        assert db.get(AdvanceRequest, advances[0].id).status == "paid"

    cannot_edit_paid = client.post(
        f"/payroll/items/{item_id}/update",
        data={
            "csrf_token": token,
            "attendance_bonus": "0",
            "performance_bonus": "0",
            "occupancy_bonus": "0",
            "overtime_hours": "0",
            "other_bonus": "0",
            "absence_days": "0",
            "lateness_deduction": "0",
            "insurance_share": "0",
            "taxes": "0",
            "other_deductions": "0",
            "note": "Should not change after payment",
        },
        follow_redirects=False,
    )
    assert cannot_edit_paid.status_code == 303
    assert "error=item" in cannot_edit_paid.headers["location"]


def test_payroll_creation_requires_approved_attendance(payroll_client):
    client = payroll_client
    login(client)
    token = csrf(client.get("/payroll"))
    with client.test_session_factory() as db:
        month = db.scalar(select(AttendanceMonth))
        month.status = "under_review"
        db.commit()

    response = client.post(
        "/payroll",
        data={"csrf_token": token, "year": "2026", "month": "10"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=create" in response.headers["location"]
    with client.test_session_factory() as db:
        assert db.scalars(select(PayrollRun)).all() == []


def test_payroll_mutations_require_csrf(payroll_client):
    client = payroll_client
    assert client.post("/payroll", data={}).status_code == 403
    login(client)
    assert client.get("/payroll").status_code == 200



def test_payroll_prorates_new_hire_by_actual_calendar_days(payroll_client):
    client = payroll_client
    login(client)
    with client.test_session_factory() as db:
        department = db.scalar(select(Department))
        employee = Employee(
            code="MY-TEST-PAY-0002",
            full_name="Synthetic Midmonth Employee",
            department_id=department.id,
            position="Test Position",
            hire_date=date(2026, 10, 16),
            status="active",
            basic_salary=Decimal("9000.00"),
            daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.flush()
        db.add(EmployeeServicePeriod(
            employee_id=employee.id,
            start_date=date(2026, 10, 16),
            end_date=None,
            start_reason="Synthetic midmonth hire",
        ))
        db.commit()
        employee_id = employee.id

    token = csrf(client.get("/payroll"))
    response = client.post(
        "/payroll",
        data={"csrf_token": token, "year": "2026", "month": "10"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    run_id = int(response.headers["location"].rsplit("/", 1)[1])
    with client.test_session_factory() as db:
        item = db.scalar(
            select(PayrollItem).where(
                PayrollItem.payroll_run_id == run_id,
                PayrollItem.employee_id == employee_id,
            )
        )
        assert item is not None
        assert item.base_salary == Decimal("4645.16")
        assert item.employee_name_snapshot == "Synthetic Midmonth Employee"


def test_the_month_screen_warns_about_open_review_items_before_any_attempt(payroll_client):
    """Mo's decision (5 Dec 2026 09:37): the month warns on its own screen and asks for an acknowledgement.

    The warning used to appear only after HR tried to create the run, which is too late for anyone to see it before
    they start (Instinct, 10 Dec 2026). The acknowledgement still gates the run, and the run still goes through once HR
    gives it.
    """
    from app.threeway_review_store import NOTE_SOURCE, _list_day

    client = payroll_client
    payload = {
        "source": NOTE_SOURCE, "run_id": 1,
        "period_start": "2026-10-01", "period_end": "2026-10-31",
        "employee_id": client.test_employee_id, "work_date": "2026-10-07",
        "sources_present": ["fingerprint", "schedule", "department"],
        "issues": [{"code": "schedule_off_or_leave_but_punched", "sources": ["schedule", "fingerprint"],
                    "difference": {"schedule": "OFF", "fingerprint": "09:00-17:00"}}],
        "verdict_hash": "0" * 64,
    }
    with client.test_session_factory.begin() as db:
        _list_day(db, record=None, payload=payload, actor="payroll-admin")

    login(client)
    page = client.get("/payroll")
    # The sentence is Mo's own approved wording, printed before any attempt.
    assert "توجد بنود مراجعة مصادر مفتوحة لهذا الشهر" in page.text

    token = csrf(page)
    refused = client.post("/payroll", data={"csrf_token": token, "year": "2026", "month": "10"},
                          follow_redirects=False)
    assert refused.status_code == 303
    assert refused.headers["location"].startswith("/payroll?error=create_threeway")

    acknowledgement = client.get(refused.headers["location"])
    done = client.post("/payroll", data={"csrf_token": csrf(acknowledgement), "year": "2026", "month": "10",
                                         "threeway_ack": "1"}, follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"].startswith("/payroll/runs/")


def test_the_month_warning_and_the_dashboard_chart_read_the_cairo_calendar_not_the_host_clock(payroll_client, monkeypatch):
    """Half past midnight in Cairo is still the previous evening in UTC, and the two disagree about which month it is.

    The window the warning scans is the last thirteen months counted from the Cairo first of the month. Frozen at
    00:30 Cairo on 1 January (23:30 UTC on 31 December), a host clock puts December 2025 inside that window and the
    Cairo clock leaves it out, so a review item from that month says which clock the screen read.

    The dashboard's six-month charts count their months from the same clock (`app/main.py:1467`), and the two months
    at the ends of the window say the same thing: the Cairo chart starts at 2026-08 and ends at 2027-01, the host
    chart starts at 2026-07 and ends at 2026-12. Both screens are read here, so one frozen clock covers both places
    that used to read `date.today()`.
    """
    from datetime import UTC

    import app.main as main_module
    from app import open_month
    from app.threeway_review_store import NOTE_SOURCE, _list_day

    frozen = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)   # 2027-01-01 01:30 Africa/Cairo

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen.astimezone(tz) if tz is not None else frozen.replace(tzinfo=None)

    class FrozenDate(date):
        @classmethod
        def today(cls):
            return frozen.date()          # the host clock, which is still 31 December

    monkeypatch.setattr(open_month, "datetime", FrozenDatetime)
    monkeypatch.setattr(main_module, "date", FrozenDate)

    def seed(start, end, work_date):
        payload = {
            "source": NOTE_SOURCE, "run_id": 1,
            "period_start": start, "period_end": end,
            "employee_id": payroll_client.test_employee_id, "work_date": work_date,
            "sources_present": ["fingerprint", "schedule", "department"],
            "issues": [{"code": "schedule_off_or_leave_but_punched", "sources": ["schedule", "fingerprint"],
                        "difference": {"schedule": "OFF", "fingerprint": "09:00-17:00"}}],
            "verdict_hash": "0" * 64,
        }
        with payroll_client.test_session_factory.begin() as db:
            _list_day(db, record=None, payload=payload, actor="payroll-admin")

    seed("2025-12-01", "2025-12-31", "2025-12-07")          # thirteen months back on the host clock, outside Cairo's
    login(payroll_client)
    page = payroll_client.get("/payroll")
    assert "توجد بنود مراجعة مصادر مفتوحة" not in page.text, "the window counted from the host clock, not Cairo"

    seed("2027-01-01", "2027-01-31", "2027-01-07")          # the Cairo month itself
    page = payroll_client.get("/payroll")
    assert "توجد بنود مراجعة مصادر مفتوحة" in page.text
    assert "1/2027" in page.text
    assert "12/2025" not in page.text

    # The dashboard's six-month charts, which counted their months from the host clock until 10 Dec 2026. Each bar
    # carries its month in the title attribute, so the window is readable without rendering the page.
    dashboard = payroll_client.get("/")
    assert dashboard.status_code == 200
    assert 'title="2027-01:' in dashboard.text, "the chart counted its six months from the host clock, not Cairo"
    assert 'title="2026-08:' in dashboard.text, "the chart's oldest month is not six months back from Cairo's"
    assert 'title="2026-07:' not in dashboard.text


def test_the_run_page_says_which_days_payroll_never_charges_lateness(payroll_client):
    """The zero is visible before the net, and it counts days (11 Dec 2026).

    A day whose window the punch inferred is never charged lateness. Left unsaid, the run page showed a lateness
    deduction that silently left those days out. The notice names them, above the payroll details table.
    """
    client = payroll_client
    login(client)
    run_id = create_test_payroll_run(client)
    with client.test_session_factory.begin() as db:
        db.add(AttendanceDailyRecord(
            schedule_source="inferred", employee_id=client.test_employee_id, work_date=date(2026, 10, 6),
            status="approved", scheduled_start_at=datetime(2026, 10, 6, 8, 0),
            scheduled_end_at=datetime(2026, 10, 6, 16, 0),
            first_clock_in=datetime(2026, 10, 6, 9, 0), last_clock_out=datetime(2026, 10, 6, 16, 0)))
    page = client.get("/payroll/runs/%d" % run_id)
    assert page.status_code == 200
    html = page.text
    assert "التأخير مش محتسب لعدم وجود جدول شفتات معتمد" in html
    assert "2026-10-06" in html
    assert html.index("التأخير مش محتسب") < html.index("تفاصيل الرواتب")


def test_a_refused_register_approval_says_which_rule_refused(payroll_client):
    """Four different refusals reached HR as one word: "check that HR sent it and finance approved it" (11 Dec 2026)."""
    from app.payroll_register_flow import RegisterFlowError
    from app.refusal_messages import RECEIPT_SENTENCES, owner_message

    client = payroll_client
    login(client)
    run_id = create_test_payroll_run(client)
    token = csrf(client.get(f"/payroll/runs/{run_id}"))
    refused = client.post(
        f"/payroll/runs/{run_id}/register-approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert refused.status_code == 303
    assert refused.headers["location"].endswith("?error=approve_role")
    page = client.get(refused.headers["location"])
    assert RECEIPT_SENTENCES["approve_role"] in page.text
    # Each refusal keeps its own code, so the screen can never print one rule's sentence for another rule.
    for text, code in (
        ("Only the finance manager marks the register approved.", "approve_role"),
        ("HR has not sent the register to finance.", "approve_not_sent"),
        ("The register is already approved.", "approve_done"),
        ("The payroll run is not in an approvable state.", "approve_state"),
    ):
        assert owner_message(RegisterFlowError(text)) == (code, RECEIPT_SENTENCES[code])


def _card_rows(item):
    """The card's own gross and deductions for one item: whole-pound rows, summed."""
    from app.allowance_catalog import total as allowance_total
    from app.payroll_workflow import deduction_line_amounts
    from app.print_amounts import printed_total

    earnings = [item.base_salary] + [
        amount for amount in (item.attendance_bonus, item.performance_bonus, item.occupancy_bonus,
                              item.other_bonus, item.staff_reward_amount, item.overtime_amount,
                              allowance_total(item), item.leave_cash_amount)
        if amount is not None and float(amount) != 0.0]
    return printed_total(earnings), printed_total(deduction_line_amounts(item).values())


def test_the_run_screen_adds_up_like_the_printed_payslip(payroll_client):
    """A prorated month printed piastres beside a whole-pound net, so half a pound hung unexplained (11 Dec 2026).

    The card now carries the payslip's own whole-pound figures and its own gap line, and the stored net is untouched.
    """
    client = payroll_client
    login(client)
    run_id = create_test_payroll_run(client)
    with client.test_session_factory.begin() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        item.base_salary = Decimal("6633.33")  # a basic salary prorated by calendar days
        gross, deductions = _card_rows(item)
        item.net_pay = gross - deductions + 1  # one pound the printed rows cannot reach
        stored_net = item.net_pay
    page = client.get(f"/payroll/runs/{run_id}")
    assert page.status_code == 200

    def shown(name):
        match = re.search(rf'data-printed="{name}">([^<]+)<', page.text)
        assert match, name
        return Decimal(match.group(1).replace(",", ""))

    gap = re.search(r'data-printed="gap">([^<]+)<', page.text)
    assert gap, "the card must print the gap line when the rows leave one"
    assert Decimal(gap.group(1).replace(",", "")) == Decimal(1)
    assert "فرق التقريب" in page.text
    assert shown("net") == shown("gross") - shown("deductions") + Decimal(1)
    assert shown("net") == stored_net
    for name in ("gross", "deductions", "net"):  # whole pounds on the card, as on the printed page
        assert "." not in re.search(rf'data-printed="{name}">([^<]+)<', page.text).group(1)
    with client.test_session_factory() as db:
        stored = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        assert stored.net_pay == stored_net
    # A month whose rows reach the net exactly prints no gap line.
    with client.test_session_factory.begin() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        gross, deductions = _card_rows(item)
        item.net_pay = gross - deductions
        exact_net = item.net_pay
    exact = client.get(f"/payroll/runs/{run_id}")
    assert 'data-printed="gap"' not in exact.text
    assert f'data-printed="net">{exact_net:,.0f}<' in exact.text


def test_the_deduction_detail_total_is_the_card_total(payroll_client, monkeypatch):
    """The page said "the card's total deductions" and added up lateness and absence only (11 Dec 2026).

    A line that says total must be the card's total: every component the card adds, named, and the sum the card shows.
    """
    client = payroll_client
    login(client)
    # The deduction page opens its own session; point it at this test's database, as the run page already is.
    import app.deduction_detail as deduction_detail_module
    monkeypatch.setattr(deduction_detail_module, "SessionLocal", client.test_session_factory)
    run_id = create_test_payroll_run(client)
    with client.test_session_factory.begin() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        item.lateness_deduction = Decimal("21.88")
        item.advance_deduction = Decimal("250.00")
        item.staff_sanction_amount = Decimal("75.50")
        gross, deductions = _card_rows(item)
        item.net_pay = gross - deductions  # a card that prints its lines at all, so the two screens can be compared
        item_id = item.id
    card = client.get(f"/payroll/runs/{run_id}")
    card_total = re.search(r'data-printed="deductions">([^<]+)<', card.text).group(1)

    page = client.get(f"/payroll/items/{item_id}/deduction-detail")
    assert page.status_code == 200
    footer = page.text[page.text.index('id="card-deductions"'):]
    total = re.search(r'<span>الإجمالي</span>: <bdi>([^<]+)<', footer).group(1)
    assert total == card_total
    lines = [Decimal(amount.replace(",", ""))
             for amount in re.findall(r'<li><span data-no-translate>[^<]*</span>: <bdi>([^<]+)<', footer)]
    assert len(lines) >= 3
    assert sum(lines) == Decimal(total.replace(",", ""))
    for label in ("خصم السلف", "خصم الجزاءات", "خصم تأخير/انصراف مبكر"):
        assert label in footer


def test_the_run_totals_are_the_sum_of_the_printed_figures(payroll_client):
    """The header summed stored piastres while the cards printed pounds: 6,733.33 beside 6,733 beside a register 6,155.

    Mo, 8 Dec 2026: the register's total is the sum of the printed columns, so the page totals come from the register's
    own function. Two items, because one item cannot show the difference: rounding each row and adding is a pound
    below adding the exact figures and rounding once.
    """
    from app.models import Employee
    from app.payroll_register import printed_totals

    client = payroll_client
    login(client)
    run_id = create_test_payroll_run(client)
    with client.test_session_factory.begin() as db:
        first = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        employee = Employee(code="MY-TEST-PAY-0002", full_name="Synthetic Payroll Employee Two",
                            department_id=first.employee_id and 1, position="Test Position",
                            hire_date=date(2026, 10, 1), status="active",
                            basic_salary=Decimal("9000.00"), daily_hours=Decimal(8))
        db.add(employee)
        db.flush()
        second = PayrollItem(payroll_run_id=run_id, employee_id=employee.id,
                             employee_code_snapshot="MY-TEST-PAY-0002",
                             employee_name_snapshot="Synthetic Payroll Employee Two",
                             department_name_snapshot="Payroll Test Department", position_snapshot="Test Position",
                             salary_basis=Decimal("9000.00"), base_salary=Decimal("6633.33"),
                             daily_hours=Decimal(8))
        db.add(second)
        db.flush()
        for item in (first, second):
            item.base_salary = Decimal("6633.33")      # prorated by calendar days
            item.attendance_bonus = Decimal("300.17")
            item.absence_deduction = Decimal("150.00")
            item.net_pay = Decimal(6933)             # stored whole pounds, as the engine stores it
    page = client.get(f"/payroll/runs/{run_id}")
    assert page.status_code == 200

    def total(name):
        match = re.search(rf'data-total="{name}">([^<]+)<', page.text)
        assert match, name
        return Decimal(match.group(1).replace(",", ""))

    with client.test_session_factory() as db:
        items = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id)
                           .order_by(PayrollItem.employee_id)).all()
        earn, ded, net, carried = printed_totals(items)
        assert len(items) == 2
        assert carried == Decimal(0)
    assert (total("gross"), total("deductions"), total("net")) == (earn, ded, net)
    assert total("gross") - total("deductions") == total("net")
    # Whole pounds in the header, as the cards and the register print them: the old header read 13,967.00 beside a card
    # that printed 13,967, and "إجمالي المتبقي" carried piastres nobody can pay.
    for name in ("gross", "deductions", "net"):
        assert "." not in re.search(rf'data-total="{name}">([^<]+)<', page.text).group(1), name
    assert "." not in re.search(r'إجمالي المتبقي</span>: <bdi>([^<]+)<', page.text).group(1)


def test_the_run_header_calls_a_carried_amount_carried_not_a_rounding_difference(payroll_client):
    """The header printed the amount carried to next month as «فرق التقريب» (12 Dec 2026).

    A shortfall row holds its net at zero and puts the excess in the carried column, so earnings minus deductions sat
    500 above the net and the header called the difference rounding. That header is the screen the month is approved
    from, so the reader approved a payroll whose own header named a carry a rounding error. Measured on the H90-02
    fixture: basic 1,000, deductions 1,500, net 0, carried 500, and the header read «فرق التقريب» 500.
    """
    from app.payroll_register import printed_totals

    client = payroll_client
    login(client)
    run_id = create_test_payroll_run(client)
    with client.test_session_factory.begin() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        for field in ("attendance_bonus", "performance_bonus", "occupancy_bonus", "other_bonus",
                      "staff_reward_amount", "overtime_amount", "leave_cash_amount", "other_deductions"):
            setattr(item, field, Decimal("0.00"))
        item.base_salary = Decimal("1000.00")
        item.absence_deduction = Decimal("1500.00")
        item.net_pay = Decimal("0.00")
        item.carried_out_amount = Decimal("500.00")
    page = client.get(f"/payroll/runs/{run_id}")
    assert page.status_code == 200
    # The carry is named as a carry, in the header, with its own figure.
    carried = re.search(r'data-total="carried">([^<]+)<', page.text)
    assert carried, "the header names no carried amount"
    assert Decimal(carried.group(1).replace(",", "")) == Decimal(500)
    assert "مرحَّل إلى الشهر التالي" in page.text
    # And it is no longer called rounding.
    assert "فرق التقريب" not in page.text

    with client.test_session_factory() as db:
        items = db.scalars(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id)).all()
        earn, ded, net, printed_carried = printed_totals(items)
    assert (net, printed_carried) == (Decimal(0), Decimal(500))
    # The register's own equation still closes: earnings - deductions + carried = net, so the register and the
    # report print the same row they printed before this change. The earnings and deductions are read off the item
    # (the fixture employee carries allowance rows of its own), so the equation is the assertion, not the totals.
    assert earn - ded + printed_carried == net


def test_a_figure_above_the_money_ceiling_names_the_ceiling_not_the_attendance(payroll_client, monkeypatch):
    """The route used to guess the error code from the exception's English words.

    PayrollAmountCeilingError carries code "allowance_ceiling", and no word of its sentence matched, so it fell to
    "create" and the cashier read «يجب اعتماد الحضور للشهر نفسه» while the real cause was one figure above the money
    column ceiling - a direction to the wrong place entirely (review, 11 Dec 2026).
    """
    from decimal import Decimal as D

    import app.main as main_module
    from app.payroll_workflow import PayrollAmountCeilingError

    client = payroll_client
    login(client)

    def refused(*_args, **_kwargs):
        raise PayrollAmountCeilingError("base_salary", D(10000000000000))

    monkeypatch.setattr(main_module, "create_payroll_run", refused)
    response = client.post("/payroll", data={"csrf_token": csrf(client.get("/payroll")),
                                             "year": "2026", "month": "10"}, follow_redirects=False)
    assert response.status_code == 303
    location = response.headers["location"]
    assert "error=allowance_ceiling" in location, location
    assert "field=base_salary" in location and "amount=10000000000000" in location, location

    from app.i18n import translate_text
    expected = {
        "ar": ("الراتب الأساسي", "أقصى مبلغ يقبله البرنامج"),
        "en": ("the basic salary", "above the largest amount the program accepts"),
        "zh": ("基本工资", "超过程序允许的最大金额"),
    }
    attendance_sentence = translate_text(
        "تعذر إنشاء مسير الرواتب. يجب اعتماد الحضور للشهر نفسه، ولا يجوز تكرار مسير الشهر.", "ar")
    for language, (cell, ceiling_phrase) in expected.items():
        client.cookies.set("my_hr_language", language)
        page = client.get(location)
        assert page.status_code == 200
        assert cell in page.text, (language, page.text[:200])
        assert ceiling_phrase in page.text, (language, "the page does not name the ceiling")
        assert "10000000000000" in page.text, (language, "the refused figure is not on the page")
        wrong = translate_text(attendance_sentence, language)
        assert wrong not in page.text, (language, "the attendance sentence is back on a ceiling refusal")
    client.cookies.delete("my_hr_language")


def test_each_refused_month_carries_its_own_code_and_the_route_does_not_read_english(payroll_client, monkeypatch):
    """The five month refusals send the code the payroll page branches on, and the route maps none of them by text."""
    import app.main as main_module
    from app.payroll_workflow import NoEmployeeInServiceError, PayrollCreateError

    client = payroll_client
    login(client)
    cases = [
        (PayrollCreateError("create_unapproved", "Attendance for this exact month must be fully approved before payroll."),
         "create_unapproved"),
        (PayrollCreateError("create_threeway", "Open three-way review items for this month must be acknowledged before payroll."),
         "create_threeway"),
        (PayrollCreateError("create_exists", "A payroll run already exists for this month."), "create_exists"),
        (PayrollCreateError("create_earlier_open", "An earlier payroll run is still open; close it before creating a later month."),
         "create_earlier_open"),
        (NoEmployeeInServiceError("No employee is in service in 2026-10, so there is no payroll run to create."),
         "create_no_employees"),
    ]
    for exc, code in cases:
        monkeypatch.setattr(main_module, "create_payroll_run",
                            lambda *_a, _refusal=exc, **_k: (_ for _ in ()).throw(_refusal))
        response = client.post("/payroll", data={"csrf_token": csrf(client.get("/payroll")),
                                                 "year": "2026", "month": "10"}, follow_redirects=False)
        assert response.status_code == 303
        assert f"error={code}" in response.headers["location"], (code, response.headers["location"])
        # The page has a sentence for each code, so none of them falls through to the neutral line.
        page = client.get(response.headers["location"])
        assert "حدث خطأ غير متوقع" not in page.text, (code, "fell through to the neutral sentence")


def test_no_money_route_guesses_an_error_code_from_a_sentence():
    """A route that reads the words of a refusal to pick a code breaks the moment the words change."""
    import pathlib

    source = pathlib.Path("app/main.py").read_text(encoding="utf-8")
    for needle in ('"already exists" in text', '"No employee is in service" in text', '"fully approved" in text',
                   '"must be acknowledged" in text', '"earlier payroll run" in text'):
        assert needle not in source, f'the payroll route reads the refusal sentence again: {needle}'

"""Route acceptance tests for administrator-managed leave and balance history."""
import re
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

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
    AuditLog,
    Department,
    Employee,
    EmployeeCodeCounter,
    LeaveBalanceTransaction,
    LeaveRecord,
    LeaveType,
)
from app.security import hash_password
from tests.shared_test_db import file_backed_engine


@pytest.fixture()
def leave_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_leave_routes.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    with factory() as db:
        admin = AdminAccount(
            username="leave-admin",
            password_hash=hash_password("Leave-Test-Password-123!"),
            active=True,
        )
        department = Department(name="Leave Test Department", active=True)
        db.add_all([admin, department, EmployeeCodeCounter(id=1, last_number=0)])
        db.flush()
        employee = Employee(
            code="MY-TEST-0001",
            full_name="Synthetic Leave Employee",
            department_id=department.id,
            position="Test Position",
            hire_date=date.today() - timedelta(days=365),
            status="active",
            basic_salary=Decimal("5000.00"),
            daily_hours=Decimal("8"),
        )
        annual = LeaveType(
            code="annual", name_ar="سنوية", name_en="Annual",
            is_paid=True, tracks_balance=True, active=True,
        )
        sick = LeaveType(
            code="sick", name_ar="مرضية", name_en="Sick",
            is_paid=True, tracks_balance=True, active=True,
        )
        casual = LeaveType(
            code="casual", name_ar="عارضة", name_en="Casual",
            is_paid=True, tracks_balance=True, active=True,
        )
        db.add_all([employee, annual, sick, casual])
        db.commit()
        employee_id = employee.id
        annual_id = annual.id
        casual_id = casual.id

    def override_get_db():
        with factory() as db:
            yield db

    class FixedAdvanceDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 17)

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    monkeypatch.setattr("app.main.date", FixedAdvanceDate)
    monkeypatch.setattr("app.main.today_cairo", FixedAdvanceDate.today)
    monkeypatch.setattr("app.advance_workflow.date", FixedAdvanceDate)
    monkeypatch.setattr("app.advance_workflow.today_cairo", FixedAdvanceDate.today)
    try:
        with TestClient(app) as client:
            client.test_employee_id = employee_id
            client.test_annual_id = annual_id
            client.test_casual_id = casual_id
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
            "username": "leave-admin",
            "password": "Leave-Test-Password-123!",
            "csrf_token": csrf(page),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_leave_balance_is_deducted_once_and_restored_on_cancellation(leave_client):
    client = leave_client
    login(client)
    token = csrf(client.get("/leave"))

    opening = client.post(
        "/leave/balances",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "leave_type_id": client.test_annual_id,
            "transaction_type": "opening",
            "days_delta": "10",
            "reason": "Synthetic opening balance",
        },
        follow_redirects=False,
    )
    assert opening.status_code == 303

    start = date.today() + timedelta(days=10)
    created = client.post(
        "/leave/records",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "leave_type_id": client.test_annual_id,
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=2)).isoformat(),
            "charged_days": "3",
            "reason": "Synthetic planned annual leave",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303

    with client.test_session_factory() as db:
        record = db.scalar(select(LeaveRecord))
        record_id = record.id
        assert record.status == "draft"
        assert record.calendar_days == 3

    confirmed = client.post(
        f"/leave/records/{record_id}/confirm",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert confirmed.status_code == 303

    # A second confirmation cannot create a second deduction.
    repeated = client.post(
        f"/leave/records/{record_id}/confirm",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert repeated.status_code == 303
    assert "error=confirm" in repeated.headers["location"]

    with client.test_session_factory() as db:
        record = db.get(LeaveRecord, record_id)
        transactions = db.scalars(
            select(LeaveBalanceTransaction).where(
                LeaveBalanceTransaction.leave_record_id == record_id,
                LeaveBalanceTransaction.transaction_type == "leave_use",
            )
        ).all()
        assert record.status == "confirmed"
        assert len(transactions) == 1
        assert Decimal(str(transactions[0].days_delta)) == Decimal("-3.00")

    cancelled = client.post(
        f"/leave/records/{record_id}/cancel",
        data={"csrf_token": token, "reason": "Synthetic cancellation"},
        follow_redirects=False,
    )
    assert cancelled.status_code == 303

    repeated_cancel = client.post(
        f"/leave/records/{record_id}/cancel",
        data={"csrf_token": token, "reason": "Repeated cancellation"},
        follow_redirects=False,
    )
    assert repeated_cancel.status_code == 303
    assert "error=cancel" in repeated_cancel.headers["location"]

    with client.test_session_factory() as db:
        record = db.get(LeaveRecord, record_id)
        entries = db.scalars(
            select(LeaveBalanceTransaction).where(
                LeaveBalanceTransaction.employee_id == client.test_employee_id,
                LeaveBalanceTransaction.leave_type_id == client.test_annual_id,
            )
        ).all()
        assert record.status == "cancelled"
        assert len(entries) == 3
        assert sum((Decimal(str(item.days_delta)) for item in entries), Decimal("0")) == Decimal("10.00")
        actions = db.scalars(select(AuditLog.action)).all()
        assert "leave_confirmed" in actions
        assert "leave_cancelled" in actions


def test_recording_needs_no_request_notice_and_confirmation_can_make_balance_negative(leave_client):
    client = leave_client
    login(client)
    token = csrf(client.get("/leave"))
    start = date.today() + timedelta(days=1)

    short_notice = client.post(
        "/leave/records",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "leave_type_id": client.test_annual_id,
            "start_date": start.isoformat(),
            "end_date": start.isoformat(),
            "charged_days": "1",
            "reason": "Synthetic short-notice test",
        },
        follow_redirects=False,
    )
    assert short_notice.status_code == 303
    assert short_notice.headers["location"] == "/leave"
    # Separate period avoids overlap with the successfully recorded planned leave.
    start += timedelta(days=3)

    emergency = client.post(
        "/leave/records",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "leave_type_id": client.test_casual_id,
            "start_date": start.isoformat(),
            "end_date": start.isoformat(),
            "charged_days": "1",
            "reason": "Synthetic emergency exception",
        },
        follow_redirects=False,
    )
    assert emergency.status_code == 303
    with client.test_session_factory() as db:
        record = db.scalar(select(LeaveRecord))
        record_id = record.id
        assert record.status == "draft"

    # Confirming without any balance is a deduction above the available days, so it now waits for HR's explicit approval
    # and a written reason (9 Dec 2026) instead of silently making the balance negative.
    insufficient = client.post(
        f"/leave/records/{record_id}/confirm",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert insufficient.status_code == 303
    assert insufficient.headers["location"] == f"/leave?overdraft={record_id}"
    insufficient = client.post(
        f"/leave/records/{record_id}/confirm",
        data={"csrf_token": token, "overdraft_reason": "Synthetic HR approval"},
        follow_redirects=False,
    )
    assert insufficient.status_code == 303
    assert "error=confirm" not in insufficient.headers["location"]
    with client.test_session_factory() as db:
        record = db.get(LeaveRecord, record_id)
        assert record.status == "confirmed"
        entries = db.scalars(select(LeaveBalanceTransaction)).all()
        assert len(entries) == 1 and entries[0].days_delta == Decimal("-1")


def test_leave_page_and_mutations_require_the_single_admin_and_csrf(leave_client):
    client = leave_client
    assert client.get("/leave").status_code == 401
    assert client.post("/leave/records", data={}).status_code == 403
    login(client)
    assert client.get("/leave").status_code == 200
    assert client.post("/leave/balances", data={}).status_code == 403


def test_overlapping_leave_records_for_same_employee_are_rejected(leave_client):
    client = leave_client
    login(client)
    token = csrf(client.get("/leave"))
    start = date.today() + timedelta(days=14)

    first = client.post(
        "/leave/records",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "leave_type_id": client.test_annual_id,
            "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=2)).isoformat(),
            "charged_days": "3",
            "reason": "Synthetic first leave",
        },
        follow_redirects=False,
    )
    assert first.status_code == 303
    assert first.headers["location"] == "/leave"

    overlapping = client.post(
        "/leave/records",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "leave_type_id": client.test_casual_id,
            "start_date": (start + timedelta(days=1)).isoformat(),
            "end_date": (start + timedelta(days=1)).isoformat(),
            "charged_days": "1",
            "reason": "Synthetic overlapping emergency leave",
        },
        follow_redirects=False,
    )
    assert overlapping.status_code == 303
    assert "error=overlap" in overlapping.headers["location"]

    with client.test_session_factory() as db:
        records = db.scalars(select(LeaveRecord)).all()
        assert len(records) == 1
        assert records[0].start_date == start


def valid_advance_date():
    # Synthetic date window is fixed to 17 November 2026 by leave_client.
    return date(2026, 11, 16)


def test_advance_window_cap_approval_payment_and_next_payroll_month(leave_client):
    client = leave_client
    login(client)
    token = csrf(client.get("/advances"))
    requested_on = valid_advance_date()

    first = client.post(
        "/advances",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "request_date": requested_on.isoformat(),
            "amount": "1200.00",
            "reason": "Synthetic advance request",
            "submission_key": uuid4().hex,
        },
        follow_redirects=False,
    )
    assert first.status_code == 303
    assert first.headers["location"] == "/advances"

    over_limit = client.post(
        "/advances",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "request_date": requested_on.isoformat(),
            "amount": "100.00",
            "reason": "Synthetic request exceeding remaining cap",
            "submission_key": uuid4().hex,
        },
        follow_redirects=False,
    )
    assert over_limit.status_code == 303
    assert "error=request" in over_limit.headers["location"]

    with client.test_session_factory() as db:
        request = db.scalar(select(AdvanceRequest))
        request_id = request.id
        assert request.status == "pending"
        assert request.salary_basis == Decimal("5000.00")
        assert request.payroll_month == date(requested_on.year, requested_on.month, 1)

    approved = client.post(
        f"/advances/{request_id}/approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert approved.status_code == 303

    paid = client.post(
        f"/advances/{request_id}/paid",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert paid.status_code == 303

    repeated_paid = client.post(
        f"/advances/{request_id}/paid",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert repeated_paid.status_code == 303
    assert "error=paid" in repeated_paid.headers["location"]

    # A paid advance remains outstanding until payroll actually deducts it,
    # even when a later request belongs to a different request/payroll month.
    if requested_on.month == 1:
        other_month = date(requested_on.year - 1, 12, 16)
    else:
        other_month = date(requested_on.year, requested_on.month - 1, 16)
    second_month_request = client.post(
        "/advances",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "request_date": other_month.isoformat(),
            "amount": "100.00",
            "reason": "Synthetic cross-month outstanding cap test",
            "submission_key": uuid4().hex,
        },
        follow_redirects=False,
    )
    assert second_month_request.status_code == 303
    assert "error=request" in second_month_request.headers["location"]

    with client.test_session_factory() as db:
        request = db.get(AdvanceRequest, request_id)
        assert request.status == "paid"
        assert request.amount == Decimal("1200.00")
        assert request.deducted_at is None
        actions = db.scalars(select(AuditLog.action)).all()
        assert "advance_requested" in actions
        assert "advance_approved" in actions
        assert "advance_paid" in actions


def test_advance_request_outside_window_and_unauthorized_access_are_rejected(leave_client):
    client = leave_client
    assert client.get("/advances").status_code == 401
    assert client.post("/advances", data={}).status_code == 403
    login(client)
    token = csrf(client.get("/advances"))
    requested_on = valid_advance_date()
    invalid_date = requested_on.replace(day=14)

    response = client.post(
        "/advances",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "request_date": invalid_date.isoformat(),
            "amount": "500.00",
            "reason": "Synthetic invalid-window request",
            "submission_key": uuid4().hex,
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=request" in response.headers["location"]
    with client.test_session_factory() as db:
        assert db.scalars(select(AdvanceRequest)).all() == []

def test_balance_entry_requires_nonblank_reason(leave_client):
    from app.leave_workflow import add_balance_entry

    client = leave_client
    with client.test_session_factory() as db:
        leave_type = db.get(LeaveType, client.test_annual_id)
        with pytest.raises(ValueError, match="reason is required"):
            add_balance_entry(
                db,
                employee_id=client.test_employee_id,
                leave_type=leave_type,
                transaction_type="opening",
                days_delta=Decimal("5"),
                reason="   ",
                actor="leave-admin",
            )

def test_installment_advance_exceeds_regular_cap_and_uses_request_month_schedule(leave_client):
    client = leave_client
    login(client)
    token = csrf(client.get("/advances"))
    requested_on = valid_advance_date()

    created = client.post(
        "/advances",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "request_date": requested_on.isoformat(),
            "amount": "6000.00",
            "advance_type": "installment",
            "reason": "Synthetic large advance with installments",
            "submission_key": uuid4().hex,
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    assert created.headers["location"] == "/advances"

    with client.test_session_factory() as db:
        request = db.scalar(select(AdvanceRequest))
        request_id = request.id
        assert request.advance_type == "installment"
        assert request.payroll_month == date(2026, 11, 1)

    approved = client.post(
        f"/advances/{request_id}/approve",
        data={"csrf_token": token, "installment_count": "6"},
        follow_redirects=False,
    )
    assert approved.status_code == 303

    paid = client.post(
        f"/advances/{request_id}/paid",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert paid.status_code == 303

    with client.test_session_factory() as db:
        request = db.get(AdvanceRequest, request_id)
        schedule = db.scalars(
            select(AdvanceInstallment)
            .where(AdvanceInstallment.advance_request_id == request_id)
            .order_by(AdvanceInstallment.installment_number)
        ).all()
        assert request.status == "paid"
        assert len(schedule) == 6
        assert [item.payroll_month for item in schedule] == [
            date(2026, 11, 1), date(2026, 12, 1),
            date(2027, 1, 1), date(2027, 2, 1),
            date(2027, 3, 1), date(2027, 4, 1),
        ]
        assert [item.scheduled_payment_date for item in schedule] == [
            date(2026, 12, 5), date(2027, 1, 5), date(2027, 2, 5),
            date(2027, 3, 5), date(2027, 4, 5), date(2027, 5, 5),
        ]
        assert sum((Decimal(item.amount) for item in schedule), Decimal("0.00")) == Decimal("6000.00")
        assert all(Decimal(item.amount) == Decimal("1000.00") for item in schedule)



def test_custom_leave_type_needs_only_the_arabic_name(leave_client):
    """Arabic is typed once. English and Chinese fill at save from the glossary; a gap is flagged and never blocks."""
    client = leave_client
    login(client)
    token = csrf(client.get("/leave"))
    created = client.post(
        "/leave/types",
        data={"code": "study", "name_ar": "دراسة", "is_paid": "yes", "csrf_token": token},
        follow_redirects=False,
    )
    assert created.status_code == 303 and "error" not in created.headers["location"]
    with client.test_session_factory() as db:
        kind = db.scalar(select(LeaveType).where(LeaveType.code == "study"))
        assert kind is not None and kind.name_ar == "دراسة"
    token = csrf(client.get("/leave"))
    typed = client.post(
        "/leave/types",
        data={"code": "hajj", "name_ar": "حج", "name_en": "Hajj", "name_zh": "朝觐假", "is_paid": "yes", "csrf_token": token},
        follow_redirects=False,
    )
    assert typed.status_code == 303 and "error" not in typed.headers["location"]

    client.get("/language/zh", follow_redirects=False)
    assert "朝觐假" in client.get("/leave").text
    client.get("/language/en", follow_redirects=False)
    assert "Hajj" in client.get("/leave").text
    client.get("/language/ar", follow_redirects=False)
    assert "حج" in client.get("/leave").text


def test_negative_opening_writer_refuses_before_ledger_or_audit_mutation(leave_client):
    from sqlalchemy import func
    from app.leave_workflow import add_balance_entry
    with leave_client.test_session_factory() as db:
        kind = db.get(LeaveType, leave_client.test_annual_id)
        before = (db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)),
                  db.scalar(select(func.count()).select_from(AuditLog)))
        with pytest.raises(ValueError, match="Negative opening"):
            add_balance_entry(db, employee_id=leave_client.test_employee_id,
                leave_type=kind, transaction_type="opening", days_delta=Decimal("-2"),
                reason="Synthetic negative manual opening", actor="leave-admin")
        db.flush()
        assert (db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)),
                db.scalar(select(func.count()).select_from(AuditLog))) == before
        assert not db.new and not db.dirty and not db.deleted

def test_the_leave_screen_names_the_month_a_retroactive_entry_was_about(leave_client):
    """An entry placed in the open month says which month it was really about, and a moved-date collision is shown as
    a conflict to review rather than hidden (16 Dec 2026)."""
    client = leave_client
    login(client)
    with client.test_session_factory() as db:
        record = LeaveRecord(
            employee_id=client.test_employee_id, leave_type_id=client.test_annual_id,
            start_date=date(2026, 12, 10), end_date=date(2026, 12, 12), calendar_days=3,
            charged_days=Decimal("3"), reason="Synthetic retroactive entry", status="draft",
            created_by="leave-admin", retroactive_for_month=date(2026, 11, 1),
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        db.add(AuditLog(actor="leave-admin", action="leave_retroactive_dates_conflict",
                        entity_type="leave_record", entity_id=str(record.id),
                        reason="The moved dates overlap leave record 1."))
        db.commit()
    page = client.get("/leave")
    assert page.status_code == 200
    assert "بأثر رجعي عن شهر" in page.text
    assert "11/2026" in page.text or "نوفمبر" in page.text, "the month it was about is on the page"
    assert "تتعارض مع إجازة أخرى" in page.text
    # The warning the owner reads has its own wording in the other two languages, and the audit row behind it has a
    # label on the audit screen rather than printing its code.
    from app import i18n
    warning = "التواريخ بعد التحريك لشهر الوجهة تتعارض مع إجازة أخرى. السجل محفوظ بتواريخه الأصلية ويحتاج مراجعة."
    assert warning in i18n.EN and warning in i18n.ZH, "the warning must read in all three languages"
    from app.audit_display import ACTION_LABELS
    label = ACTION_LABELS["leave_retroactive_dates_conflict"]
    assert label in i18n.EN and label in i18n.ZH, "the audit row's label must read in all three languages"

def test_the_leave_page_asks_the_database_only_for_the_audit_lines_of_the_rows_it_shows(leave_client):
    """The three audit lookups behind the page's notes read every row of their action with no bound, so the page grew
    with the ledger. This watches the statements the page actually sends (reviewer, 16 Dec 2026: the source-text pin
    passed on a condition that read the whole ledger again, so it is behaviour now)."""
    from sqlalchemy import event

    client = leave_client
    login(client)
    with client.test_session_factory() as db:
        record = LeaveRecord(
            employee_id=client.test_employee_id, leave_type_id=client.test_annual_id,
            start_date=date(2026, 12, 1), end_date=date(2026, 12, 2), calendar_days=2,
            charged_days=Decimal("2"), reason="Synthetic overdraft", status="draft",
            created_by="leave-admin",
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        on_page = str(record.id)
        db.add_all([
            AuditLog(actor="leave-admin", action="leave_overdraft_approved", entity_type="leave_record",
                     entity_id=on_page, reason="Approved above the available days."),
            AuditLog(actor="leave-admin", action="leave_overdraft_approved", entity_type="leave_record",
                     entity_id="987654", reason="A record this page does not show."),
        ])
        db.commit()
    engine = client.test_session_factory.kw["bind"]
    seen = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if "audit_log" in statement.lower():
            seen.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", capture)
    try:
        page = client.get("/leave")
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert page.status_code == 200
    assert seen, "the page reads the audit lines behind its notes"
    for statement, parameters in seen:
        flat = " ".join(statement.lower().split())
        assert "from audit_log" in flat, flat
        assert "entity_id in" in flat, "an audit lookup reads the whole ledger again: " + flat
        # The reviewer's mutation kept the IN clause and OR'd it with "id IS NOT NULL", which reads every row again.
        assert " or " not in flat and "is not null" not in flat, "the lookup is not bounded: " + flat
        asked = [str(value) for value in (parameters or ())]
        assert "987654" not in asked, "the page asked for an audit row it does not show: " + flat
        numeric = {value for value in asked if value.isdigit()}
        assert numeric <= {on_page}, f"asked for ids the page does not show: {numeric} vs {on_page}"

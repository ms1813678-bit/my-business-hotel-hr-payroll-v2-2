"""Acceptance tests for the salary-advance workflow and repayment month."""
import re
from datetime import date as real_date
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import AdvanceInstallment, AdvanceRequest, AdminAccount, AuditLog, Department, Employee, EmployeeCodeCounter
from app.security import hash_password
from tests.shared_test_db import file_backed_engine


@pytest.fixture()
def advance_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the threads the application starts at boot share the
    # session factory, and their rollback used to wipe the rows a fixture was still writing (see tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "advance.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        admin = AdminAccount(
            username="advance-admin",
            password_hash=hash_password("Advance-Test-Password-123!"),
            active=True,
        )
        department = Department(name="Advance Test Department", active=True)
        db.add_all([admin, department, EmployeeCodeCounter(id=1, last_number=0)])
        db.flush()
        employee = Employee(
            code="MY-TEST-ADV-0001",
            full_name="Synthetic Advance Employee",
            department_id=department.id,
            position="Test Position",
            hire_date=real_date(2024, 1, 1),
            status="active",
            basic_salary=Decimal("5000.00"),
            daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.commit()
        employee_id = employee.id

    class FixedDate(real_date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 17)

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    monkeypatch.setattr("app.main.date", FixedDate)
    monkeypatch.setattr("app.main.today_cairo", FixedDate.today)
    monkeypatch.setattr("app.advance_workflow.date", FixedDate)
    monkeypatch.setattr("app.advance_workflow.today_cairo", FixedDate.today)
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
            "username": "advance-admin",
            "password": "Advance-Test-Password-123!",
            "csrf_token": csrf(page),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303


def submit_advance(
    client, token, amount="1250.00", request_date="2026-11-17",
    advance_type="regular", submission_key=None,
):
    return client.post(
        "/advances",
        data={
            "csrf_token": token,
            "employee_id": client.test_employee_id,
            "request_date": request_date,
            "amount": amount,
            "advance_type": advance_type,
            "reason": "Synthetic advance test request",
            "submission_key": submission_key or uuid4().hex,
        },
        follow_redirects=False,
    )


def test_regular_advance_cap_approval_payment_and_request_month(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))

    created = submit_advance(client, token)
    assert created.status_code == 303
    assert created.headers["location"] == "/advances"

    over_limit = submit_advance(client, token, amount="0.01")
    assert over_limit.status_code == 303
    assert "error=request" in over_limit.headers["location"]

    with client.test_session_factory() as db:
        request = db.scalar(select(AdvanceRequest))
        assert request.status == "pending"
        assert request.request_date == real_date(2026, 11, 17)
        assert request.payroll_month == real_date(2026, 11, 1)
        assert request.salary_basis == Decimal("5000.00")
        request_id = request.id

    approved = client.post(
        f"/advances/{request_id}/approve",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert approved.status_code == 303
    bad_date = client.post(
        f"/advances/{request_id}/paid",
        data={"csrf_token": token, "paid_date": "not-a-date"},
        follow_redirects=False,
    )
    assert bad_date.status_code == 303
    assert "error=paid_date" in bad_date.headers["location"]
    with client.test_session_factory() as db:
        assert db.get(AdvanceRequest, request_id).status == "approved"
    paid = client.post(
        f"/advances/{request_id}/paid",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert paid.status_code == 303
    repeated = client.post(
        f"/advances/{request_id}/paid",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert repeated.status_code == 303
    assert "error=paid" in repeated.headers["location"]

    with client.test_session_factory() as db:
        request = db.get(AdvanceRequest, request_id)
        assert request.status == "paid"
        assert request.paid_by == "advance-admin"
        actions = db.scalars(select(AuditLog.action)).all()
        assert "advance_requested" in actions
        assert "advance_approved" in actions
        assert "advance_paid" in actions


def test_rejected_advance_releases_monthly_reserved_limit(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))

    assert submit_advance(client, token).status_code == 303
    with client.test_session_factory() as db:
        request_id = db.scalar(select(AdvanceRequest.id))

    rejected = client.post(
        f"/advances/{request_id}/reject",
        data={"csrf_token": token, "reason": "Synthetic rejection reason"},
        follow_redirects=False,
    )
    assert rejected.status_code == 303

    second = submit_advance(client, token)
    assert second.status_code == 303
    with client.test_session_factory() as db:
        requests = db.scalars(select(AdvanceRequest).order_by(AdvanceRequest.id)).all()
        assert [item.status for item in requests] == ["rejected", "pending"]


@pytest.mark.parametrize("request_date", ["2026-11-14", "2026-10-15", "2026-12-15"])
def test_advance_date_must_be_in_current_month_and_day_15_to_22(advance_client, request_date):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))
    response = submit_advance(client, token, request_date=request_date)
    assert response.status_code == 303
    assert "error=request" in response.headers["location"]
    with client.test_session_factory() as db:
        assert db.scalars(select(AdvanceRequest)).all() == []


def test_advance_page_and_mutations_require_admin_and_csrf(advance_client):
    client = advance_client
    assert client.get("/advances").status_code == 401
    assert client.post("/advances", data={}).status_code == 403
    login(client)
    assert client.get("/advances").status_code == 200
    assert client.post("/advances/1/approve", data={}).status_code == 403


def test_an_installment_advance_is_outside_the_monthly_cap_and_creates_a_schedule(advance_client):
    """Item 4 of the payroll rules the owner approved (26-28 Nov 2026, «موافق» on all twelve at 16:32): installment
    advances of 1-36 months are outside the 25% cap. A change of 10 Dec 2026 that put them under the cap was withdrawn
 the same day after the decision log was checked, so a 6000 installment on a 5000 basic is created, and it
    does not eat the month's regular room."""
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))

    created = submit_advance(client, token, amount="6000.00", advance_type="installment")
    assert created.headers["location"] == "/advances"

    with client.test_session_factory() as db:
        request = db.scalar(select(AdvanceRequest))
        assert request.advance_type == "installment"
        assert request.payroll_month == real_date(2026, 11, 1)
        assert request.cap_exception is False
        from app.advance_workflow import reserved_amount
        assert reserved_amount(db, request.employee_id, request.payroll_month) == Decimal("0.00")
        request_id = request.id

    approved = client.post(
        f"/advances/{request_id}/approve",
        data={"csrf_token": token, "installment_count": "5"},
        follow_redirects=False,
    )
    assert approved.headers["location"] == "/advances"

    with client.test_session_factory() as db:
        request = db.get(AdvanceRequest, request_id)
        assert request.status == "approved"
        rows = db.execute(
            select(AdvanceInstallment).where(
                AdvanceInstallment.advance_request_id == request_id
            ).order_by(AdvanceInstallment.installment_number)
        ).scalars().all()
        assert [row.amount for row in rows] == [Decimal("1200.00")] * 5
        assert [row.payroll_month for row in rows] == [
            real_date(2026, 11, 1), real_date(2026, 12, 1),
            real_date(2027, 1, 1), real_date(2027, 2, 1),
            real_date(2027, 3, 1),
        ]



def test_advance_page_renders_employee_without_any_advances(advance_client):
    client = advance_client
    login(client)
    page = client.get("/advances")
    assert page.status_code == 200
    assert "MY-TEST-ADV-0001" in page.text
    assert "1,250.00" in page.text and ">ج.م</span>" in page.text
    assert "0.00" in page.text


def test_advance_statuses_are_translated_to_arabic(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))

    # one month's cap covers both kinds of advance (a delegated decision of 10 Dec 2026), so the four requests share 1,250.00
    for amount, kind in (("300.00", "regular"), ("300.00", "installment"),
                         ("300.00", "installment"), ("300.00", "installment")):
        created = submit_advance(client, token, amount=amount, advance_type=kind)
        assert created.headers["location"] == "/advances"

    with client.test_session_factory() as db:
        request_ids = db.scalars(
            select(AdvanceRequest.id).order_by(AdvanceRequest.id)
        ).all()

    assert client.post(
        f"/advances/{request_ids[1]}/approve",
        data={"csrf_token": token, "installment_count": "6"},
        follow_redirects=False,
    ).status_code == 303
    assert client.post(
        f"/advances/{request_ids[2]}/approve",
        data={"csrf_token": token, "installment_count": "1"},
        follow_redirects=False,
    ).status_code == 303
    assert client.post(
        f"/advances/{request_ids[2]}/paid",
        data={"csrf_token": token},
        follow_redirects=False,
    ).status_code == 303
    assert client.post(
        f"/advances/{request_ids[3]}/reject",
        data={"csrf_token": token, "reason": "Synthetic rejection"},
        follow_redirects=False,
    ).status_code == 303

    # Default tab is pending-first; each status label renders in its tab,
    # and the full log shows every status.
    page = client.get("/advances")
    assert page.status_code == 200
    assert "معلقة" in page.text
    assert "adv-tab-active" in page.text
    for stored_status in (">pending<", ">approved<", ">paid<", ">rejected<"):
        assert stored_status not in page.text
    assert "مصروفة" not in page.text
    assert "مرفوضة" not in page.text
    approved_tab = client.get("/advances?tab=approved")
    assert approved_tab.status_code == 200
    assert "معتمدة" in approved_tab.text
    assert "معلقة" in approved_tab.text  # tab label itself
    assert ">pending<" not in approved_tab.text
    all_tab = client.get("/advances?tab=all")
    assert all_tab.status_code == 200
    for label in ("معلقة", "معتمدة", "مصروفة", "مرفوضة"):
        assert label in all_tab.text


def test_regular_advance_approval_forces_one_installment_even_when_forged(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))
    assert submit_advance(client, token, amount="1000.00").headers["location"] == "/advances"
    assert submit_advance(
        client, token, amount="250.00", advance_type="installment"
    ).headers["location"] == "/advances"

    page_before_approval = client.get("/advances")
    assert 'type="hidden" name="installment_count" value="1"' in page_before_approval.text
    assert 'name="installment_count" min="1" max="36"' in page_before_approval.text

    with client.test_session_factory() as db:
        request_id = db.scalar(
            select(AdvanceRequest.id).where(AdvanceRequest.advance_type == "regular")
        )

    approved = client.post(
        f"/advances/{request_id}/approve",
        data={"csrf_token": token, "installment_count": "12"},
        follow_redirects=False,
    )
    assert approved.status_code == 303

    with client.test_session_factory() as db:
        request = db.get(AdvanceRequest, request_id)
        rows = db.scalars(
            select(AdvanceInstallment).where(
                AdvanceInstallment.advance_request_id == request_id
            )
        ).all()
        assert request.status == "approved"
        assert len(rows) == 1
        assert rows[0].installment_number == 1

def test_duplicate_advance_form_submission_key_creates_only_one_request(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))
    submission_key = "a1b2c3d4" * 4

    first = submit_advance(
        client, token, amount="1000.00", advance_type="installment",
        submission_key=submission_key,
    )
    duplicate = submit_advance(
        client, token, amount="1000.00", advance_type="installment",
        submission_key=submission_key,
    )
    assert first.status_code == 303
    assert duplicate.status_code == 303

    with client.test_session_factory() as db:
        requests = db.scalars(select(AdvanceRequest)).all()
        submitted_actions = db.scalars(
            select(AuditLog).where(AuditLog.action == "advance_requested")
        ).all()
        idempotency_records = db.scalars(
            select(AuditLog).where(AuditLog.action == "advance_submission_accepted")
        ).all()
        assert len(requests) == 1
        assert len(submitted_actions) == 1
        assert len(idempotency_records) == 1
        assert idempotency_records[0].new_value == str(requests[0].id)

def test_duplicate_approval_rejection_and_payment_posts_do_not_duplicate_actions(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))

    # Two installments inside the month's shared cap (a delegated decision of 10 Dec 2026: both kinds count against it).
    for amount in ("600.00", "600.00"):
        assert submit_advance(
            client, token, amount=amount, advance_type="installment"
        ).headers["location"] == "/advances"

    with client.test_session_factory() as db:
        request_ids = db.scalars(
            select(AdvanceRequest.id).order_by(AdvanceRequest.id)
        ).all()

    approve_url = f"/advances/{request_ids[0]}/approve"
    approve_data = {"csrf_token": token, "installment_count": "3"}
    assert client.post(approve_url, data=approve_data, follow_redirects=False).status_code == 303
    duplicate_approval = client.post(
        approve_url, data=approve_data, follow_redirects=False
    )
    assert duplicate_approval.status_code == 303
    assert "error=approve" in duplicate_approval.headers["location"]

    paid_url = f"/advances/{request_ids[0]}/paid"
    assert client.post(
        paid_url, data={"csrf_token": token}, follow_redirects=False
    ).status_code == 303
    duplicate_payment = client.post(
        paid_url, data={"csrf_token": token}, follow_redirects=False
    )
    assert duplicate_payment.status_code == 303
    assert "error=paid" in duplicate_payment.headers["location"]

    reject_url = f"/advances/{request_ids[1]}/reject"
    reject_data = {"csrf_token": token, "reason": "Synthetic rejection"}
    assert client.post(
        reject_url, data=reject_data, follow_redirects=False
    ).status_code == 303
    duplicate_rejection = client.post(
        reject_url, data=reject_data, follow_redirects=False
    )
    assert duplicate_rejection.status_code == 303
    assert "error=reject" in duplicate_rejection.headers["location"]

    with client.test_session_factory() as db:
        requests = db.scalars(
            select(AdvanceRequest).order_by(AdvanceRequest.id)
        ).all()
        assert [item.status for item in requests] == ["paid", "rejected"]
        for action in ("advance_approved", "advance_paid", "advance_rejected"):
            assert len(db.scalars(
                select(AuditLog).where(AuditLog.action == action)
            ).all()) == 1
        assert len(db.scalars(
            select(AdvanceInstallment).where(
                AdvanceInstallment.advance_request_id == request_ids[0]
            )
        ).all()) == 3



def test_advances_page_limit_uses_same_cap_basis_as_enforcement(advance_client, monkeypatch):
    """Page limit = 25% of BASIC only; a performance bonus on the month's item does not change it."""
    from datetime import date as _d
    from decimal import Decimal as _D
    from app import main as m
    from app.models import PayrollItem, PayrollRun, Employee
    client = advance_client
    login(client)
    client.get("/advances")
    with m.SessionLocal() as db:
        emp = db.scalars(select(Employee)).first()
        start = _d.today().replace(day=1)
        run = PayrollRun(period_start=start, period_end=start, pay_date=start, status="draft", created_by="t")
        db.add(run); db.flush()
        db.add(PayrollItem(payroll_run_id=run.id, employee_id=emp.id, employee_code_snapshot="X",
                           employee_name_snapshot="A", department_name_snapshot="d", position_snapshot="p",
                           salary_basis=emp.basic_salary, base_salary=emp.basic_salary, daily_hours=_D("8"),
                           performance_bonus=_D("1000"), net_pay=_D("0"), overtime_amount=_D("0")))
        db.commit()
        expected = (_D(str(emp.basic_salary)) * _D("0.25")).quantize(_D("0.01"))
        with_bonus = ((_D(str(emp.basic_salary)) + _D("1000")) * _D("0.25")).quantize(_D("0.01"))
    after = client.get("/advances").text
    assert f"{expected:,.2f}" in after and f"{with_bonus:,.2f}" not in after.replace(f"{expected:,.2f}", "")


def test_dashboard_and_advances_page_use_the_cairo_day_not_the_server_day(advance_client, monkeypatch):
    from datetime import datetime, timezone

    import app.open_month as open_month

    instant = datetime(2026, 11, 30, 22, 30, tzinfo=timezone.utc)  # already 1 Dec in Cairo

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    class ForbiddenServerDate(real_date):
        @classmethod
        def today(cls):
            raise AssertionError("the server date must not be used")

    monkeypatch.setattr(open_month, "datetime", FrozenDateTime)
    monkeypatch.setattr("app.main.today_cairo", open_month.today_cairo)
    monkeypatch.setattr("app.main.date", ForbiddenServerDate)
    monkeypatch.setattr("app.advance_workflow.date", ForbiddenServerDate)
    client = advance_client
    login(client)
    assert client.get("/advances").status_code == 200
    assert client.get("/").status_code == 200


@pytest.mark.parametrize(
    "amount,code",
    [
        ("10000000000", "request_amount_large"),
        ("1250.005", "request_amount_decimals"),
        ("0.004", "request_amount_decimals"),
        ("1500.004", "request_amount_decimals"),
        ("100.005", "request_amount_decimals"),
        ("0", "request_amount_positive"),
        ("-5", "request_amount_positive"),
        ("NaN", "request_amount_special"),
        ("Infinity", "request_amount_special"),
        ("-Infinity", "request_amount_special"),
        ("abc", "request_amount_number"),
    ],
)
def test_an_amount_the_columns_cannot_hold_is_refused_with_a_code_not_a_failure_page(advance_client, amount, code):
    """AMT-1: 10^10 used to reach Numeric(12, 2) and fail there; a third decimal was rounded by the column.

    NaN and Infinity answered with a bare 422 page instead: the form field was a Decimal, so pydantic refused them
    before the service could answer with the amount's own sentence. Each reason now has its own code, so the screen
    says which one it is instead of one blanket sentence for all of them.
    """
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))
    response = submit_advance(client, token, amount=amount)
    assert response.status_code == 303
    assert response.headers["location"] == f"/advances?error={code}"
    with client.test_session_factory() as db:
        assert db.scalars(select(AdvanceRequest)).all() == []


def test_each_amount_refusal_says_what_is_wrong_in_three_languages(advance_client):
    """One blanket sentence made a word, a third decimal and infinity read the same. Each reason says its own."""
    client = advance_client
    login(client)
    sentences = {
        "request_amount_decimals": {
            "ar": "المبلغ فيه كسر بأكثر من منزلتين عشريتين. اكتبه بمنزلتين على الأكثر (مثال: 1500.50).",
            "en": "The amount has more than two decimals. Write it with at most two (for example 1500.50).",
            "zh": "金额的小数超过两位。请最多写两位（例如 1500.50）。",
        },
        "request_amount_number": {
            "ar": "المبلغ لازم يكون أرقامًا فقط.",
            "en": "The amount must be numbers only.",
            "zh": "金额只能包含数字。",
        },
        "request_amount_special": {
            "ar": "المبلغ لازم يكون رقمًا عاديًا، مش قيمة خاصة.",
            "en": "The amount must be an ordinary number, not a special value.",
            "zh": "金额必须是普通数字，不能是特殊值。",
        },
        "request_amount_positive": {
            "ar": "المبلغ لازم يكون أكبر من صفر.",
            "en": "The amount must be above zero.",
            "zh": "金额必须大于零。",
        },
        "request_amount_large": {
            "ar": "المبلغ أكبر من أقصى مبلغ يقبله البرنامج (9,999,999,999.99).",
            "en": "The amount is above the largest amount the program accepts (9,999,999,999.99).",
            "zh": "金额超过程序接受的最大金额（9,999,999,999.99）。",
        },
    }
    for code, by_language in sentences.items():
        for language, sentence in by_language.items():
            client.cookies.set("my_hr_language", language)
            page = client.get(f"/advances?error={code}").text
            assert sentence in page, (code, language)


def test_the_amount_sentence_names_the_amount_in_every_language(advance_client):
    """The shared request_amount sentence talks about the date window and the cap, so an amount the columns cannot
    hold read as a sentence about something else ."""
    client = advance_client
    login(client)
    sentences = {
        "ar": "أدخل المبلغ بالجنيه أكبر من صفر، بمنزلتين عشريتين على الأكثر (مثال: 100 أو 1500.50)",
        "en": "enter the amount in pounds above zero, with at most two decimals (for example 100 or 1500.50)",
        "zh": "请输入以埃镑计的金额，大于零、最多两位小数（例如 100 或 1500.50）",
    }
    for language, sentence in sentences.items():
        client.cookies.set("my_hr_language", language)
        page = client.get("/advances?error=request_amount_invalid").text
        assert sentence in page, language


def test_an_amount_with_one_decimal_is_completed_and_stored_as_money(advance_client):
    """1000.5 is 1000.50, not a rounding surprise: the figure the cap compares is the figure the row holds."""
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))
    response = submit_advance(client, token, amount="1000.5")
    assert response.status_code == 303
    assert response.headers["location"] == "/advances"
    with client.test_session_factory() as db:
        request = db.scalar(select(AdvanceRequest))
        assert request.amount == Decimal("1000.50")

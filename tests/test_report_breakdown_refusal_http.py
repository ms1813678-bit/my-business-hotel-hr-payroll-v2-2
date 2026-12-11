"""A month whose payslip lines do not add up reaches the person, not a bare 500 (11 Dec 2026).

`app.report_builder.ReportBreakdownDoesNotAddUp` inherits RuntimeError and nothing caught it: `/reports/view`,
`/reports/monthly.xlsx` and `/reports/monthly.pdf` answered a bare 500 with «تعذر إكمال العملية.», the employee's code
and the difference only reached the log, and the owner was told nothing. On a money path that is the defect: a month
that does not close has to name the payslip and by how much, in the page's language, and a download must not produce a
half-built file.

The fixture breaks one row by five pounds - far beyond whole-pound rounding - and every route is asked for it in the
three languages.
"""
import json
from base64 import b64encode
from datetime import date
from decimal import Decimal

import pytest
from itsdangerous import TimestampSigner
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ARABIC = "سطور قسيمة الموظف"
ENGLISH = "The payslip lines for employee"
CHINESE = "的工资单各行相加"
CODE = "MY-BRK-01"


@pytest.fixture()
def broken_month():
    """The real app on an in-memory database, one approved month whose single payslip is five pounds short."""
    from fastapi.testclient import TestClient

    import app.db as appdb
    from app import main as app_main
    from app.db import Base
    from app.dependencies import ROLE_SYSTEM_ADMIN
    from app.models import AdminAccount, AdminSession, Department, Employee, PayrollItem, PayrollRun

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    saved = (app_main.SessionLocal, appdb.SessionLocal)
    app_main.SessionLocal = appdb.SessionLocal = maker
    with maker() as db:
        db.add(AdminAccount(id=1, username="reports-admin", password_hash="x", active=True, role=ROLE_SYSTEM_ADMIN,
                            session_version=1, must_change_password=False, pending_credential_reset=False))
        db.add(AdminSession(id="reports-session", admin_account_id=1))
        department = Department(name="الأمن", active=True)
        db.add(department)
        db.flush()
        employee = Employee(code=CODE, full_name="Broken Payslip Guard", department_id=department.id,
                            position="Security", hire_date=date(2024, 1, 1), status="active",
                            basic_salary=Decimal("6000"), daily_hours=Decimal(8))
        db.add(employee)
        db.flush()
        run = PayrollRun(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
                         pay_date=date(2026, 11, 5), status="approved", created_by="test")
        db.add(run)
        db.flush()
        # The lines print 6,000; the stored net is 5,995. Five pounds is not rounding.
        db.add(PayrollItem(payroll_run_id=run.id, employee_id=employee.id,
                           employee_name_snapshot=employee.full_name, employee_code_snapshot=employee.code,
                           department_name_snapshot="الأمن", position_snapshot="Security",
                           salary_basis=Decimal("6000"), base_salary=Decimal("6000"), daily_hours=Decimal(8),
                           net_pay=Decimal("5995")))
        db.commit()
    cookie = _cookie(app_main)
    client = TestClient(app_main.app, raise_server_exceptions=False)
    try:
        yield client, cookie
    finally:
        app_main.SessionLocal, appdb.SessionLocal = saved


def _cookie(app_main) -> str:
    payload = {"admin_username": "reports-admin", "admin_session_version": 1, "admin_session_id": "reports-session",
               "_csrf_token": "reports-csrf"}
    raw = b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return TimestampSigner(str(app_main.settings.session_secret)).sign(raw).decode("utf-8")


VIEW = ("/reports/view?report_type=payroll&period=custom&start_date=2026-10-01&end_date=2026-10-31"
        "&fields=employee&fields=payroll")
DOWNLOADS = ("/reports/monthly.xlsx?month=2026-10&opt=1", "/reports/monthly.pdf?month=2026-10&opt=1")
LANGUAGES = ("ar", "en", "zh")
SENTENCES = {"ar": ARABIC, "en": ENGLISH, "zh": CHINESE}


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_report_view_refuses_and_names_the_payslip(broken_month, language):
    client, cookie = broken_month
    page = client.get(VIEW, headers={"cookie": f"my_hr_language={language}; session={cookie}"})
    assert page.status_code != 500, (f"the report answered 500 with {page.text[:200]!r}: the refusal is not caught")
    assert page.status_code == 409, page.status_code
    assert CODE in page.text, "the refusal does not name the employee"
    assert SENTENCES[language] in page.text, (f"the refusal is not in {language}: {page.text[:300]}")
    assert "5,995" not in page.text and "5,99" not in page.text


@pytest.mark.parametrize("path", DOWNLOADS)
@pytest.mark.parametrize("language", LANGUAGES)
def test_a_download_refuses_with_the_same_sentence_and_writes_no_file(broken_month, path, language):
    client, cookie = broken_month
    response = client.get(path, headers={"cookie": f"my_hr_language={language}; session={cookie}"})
    assert response.status_code == 409, (f"{path} in {language} answered {response.status_code}, not 409")
    assert response.headers.get("content-disposition") is None, "a refused report must not download a file"
    detail = response.json()["detail"]
    assert CODE in detail and SENTENCES[language] in detail, detail

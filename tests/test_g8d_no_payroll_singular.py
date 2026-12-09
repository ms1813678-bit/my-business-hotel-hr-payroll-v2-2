"""Patch D: the no-payroll warning reads '1 employee' (not '1 employees') in
English, in both the PDF helper (_warning_text_ar) and the HTML report view.
Arabic and Chinese forms do not inflect and stay unchanged. The render tests
drive the real /reports/view route with one active employee and no payroll
run in the period, which produces a count-1 no_payroll warning.
"""
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.dependencies import get_current_admin
from app.main import app
from app.models import AdminAccount, Department, Employee
from app.report_builder import _warning_text_ar

WARNING = {
    "ar": "موظف بدون راتب مسجل في الفترة:",
    "en": "employee with no payroll recorded in the period:",
    "zh": "名员工在本期无工资记录：",
}


def _warning(count):
    return {"kind": "no_payroll", "count": count, "details": "G8D-0001"}


def test_pdf_helper_english_singular():
    text = _warning_text_ar(_warning(1), "en")
    assert text == "1 employee with no payroll recorded in the period: G8D-0001"
    assert "employees" not in text


def test_pdf_helper_english_plural_unchanged():
    text = _warning_text_ar(_warning(3), "en")
    assert text.startswith("3 employees with no payroll recorded in the period:")


def test_pdf_helper_arabic_and_chinese_do_not_inflect():
    assert _warning_text_ar(_warning(1), "ar").startswith("1 " + WARNING["ar"])
    assert _warning_text_ar(_warning(1), "zh").startswith("1 " + WARNING["zh"])


def _factory_with_lone_employee():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        department = Department(name="G8D قسم", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(
            code="G8D-0001", full_name="موظف اختبار المفرد G8D",
            department_id=department.id, position="موظف",
            hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        ))
    return engine, factory


@pytest.fixture()
def factory(monkeypatch):
    engine, factory = _factory_with_lone_employee()
    monkeypatch.setattr("app.main.SessionLocal", factory)
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


def _payroll_view(factory, language):
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(
        username="g8d-admin", active=True
    )
    try:
        with TestClient(app) as client:
            if language != "ar":
                client.cookies.set("my_hr_language", language)
            return client.get(
                "/reports/view",
                params={
                    "report_type": "payroll",
                    "fields": ["emp_name", "emp_code"],
                    "period": "custom",
                    "start_date": "2026-11-01",
                    "end_date": "2026-11-30",
                },
            )
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_view_renders_count_one_warning_per_language(factory, language):
    response = _payroll_view(factory, language)
    assert response.status_code == 200
    assert WARNING[language] in response.text
    for other in (set(WARNING.values()) - {WARNING[language]}):
        assert other not in response.text


def test_view_english_count_one_uses_singular_branch(factory):
    """Wiring: the count-1 EN branch must be the one rendered (a template
    revert to the shared Arabic span fails this)."""
    response = _payroll_view(factory, "en")
    assert response.status_code == 200
    assert '1 <span data-no-translate>employee with no payroll recorded in the period:</span>' in response.text
    assert "employees with no payroll recorded" not in response.text


def test_view_non_english_count_one_keeps_authored_span(factory):
    for language, phrase in (("ar", WARNING["ar"]), ("zh", WARNING["zh"])):
        response = _payroll_view(factory, language)
        assert response.status_code == 200
        assert f"1 <span>{phrase}</span>" in response.text


def test_a_count_on_the_report_page_prints_without_thousands_separators(factory):
    """REP-2 on the report page (Main, 9 Dec 2026): every numeric column went through the money filter, so late
    minutes printed "1,235" on the page while the PDF printed "1235" for the same figure."""
    from app.models import PayrollItem, PayrollRun

    with factory.begin() as db:
        employee = db.query(Employee).filter(Employee.code == "G8D-0001").one()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                         pay_date=date(2026, 12, 1), status="approved", created_by="test")
        db.add(run)
        db.flush()
        db.add(PayrollItem(payroll_run_id=run.id, employee_id=employee.id,
                           employee_name_snapshot=employee.full_name, employee_code_snapshot=employee.code,
                           department_name_snapshot="G8D قسم", position_snapshot="موظف",
                           salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
                           daily_hours=Decimal("8"), net_pay=Decimal("6000"), late_minutes=1235))
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(username="g8d-admin", active=True)
    try:
        with TestClient(app) as client:
            response = client.get("/reports/view", params={
                "report_type": "attendance", "fields": ["emp_name", "att_late"],
                "period": "custom", "start_date": "2026-11-01", "end_date": "2026-11-30",
            })
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert "1235" in response.text
    assert "1,235" not in response.text

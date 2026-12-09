"""The transparent print logo reaches every printed output: the HTML report,
all four PDF exports (custom, monthly, comprehensive HR, payslip) and the two
print forms (clearance and work-start receipt, both sheets). Scope source: the
owner's own message of 29 Nov 2026 22:33, "apply the logo on the whole report",
relayed by the coordinator (recorded here as source, not as authority).
Synthetic data only (G8F prefix).
"""
import re
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.print_layout as print_layout
import app.report_builder as rb
from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.report_builder import ReportSelection
from test_forms_screens import (  # noqa: F401
    GOOD, GOOD_RECEIPT, _complete, _seed_leaver, forms_client, login, post,
)

LOGO_URL = "/static/hotel-logo-transparent.png"
# The navy band of the print forms carries the same drawing on its white rounded plate (Mo, 5 Dec 2026, through Main
# 18:56): the drawing alone sinks into the dark band. The certificates keep LOGO_URL.
BAND_LOGO_URL = "/static/hotel-logo-print-approved.png"

# The clearance sheet is refused without a linked employee (F-O2, Main 9 Dec 2026): the gate cannot check dues or debt,
# so nothing prints. These cases link one, otherwise the page comes back as the form carrying the refusal and the file
# would pass without ever rendering a sheet.
CLEARANCE = {**GOOD, "employee_id": "1"}


def _linked_leaver(client, monkeypatch):
    """A clearance sheet is refused without a linked employee whose dues and debt can be verified (F-O2, Main 9 Dec
    2026), so these cases seed the same leaver the forms tests use and mark the leave decision fresh. The dues are
    computed from that employee; nothing about the sheet's layout changes."""
    _seed_leaver(client)
    _complete(monkeypatch)


def _factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="G8F قسم", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(
            code="G8F-0002", full_name="موظف اختبار الشعار G8F", department_id=dept.id, position="موظف",
            hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(emp)
        db.flush()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                         status="approved", created_by="g8f")
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=emp.id, employee_name_snapshot=emp.full_name,
            employee_code_snapshot=emp.code, department_name_snapshot=dept.name, position_snapshot="موظف",
            salary_basis=Decimal("6000"), base_salary=Decimal("6000"), daily_hours=Decimal("8"), net_pay=Decimal("6000"),
        ))
    return engine, factory


def _custom(db):
    selection = ReportSelection()
    selection.report_type = "payroll"
    selection.period_choice = "custom"
    selection.start_date = date(2026, 11, 1)
    selection.end_date = date(2026, 11, 30)
    selection.fields = ["emp_name", "emp_code", "pay_basic", "pay_net"]
    return rb.build_custom_pdf(db, selection, language="ar")


def _monthly(db):
    return rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language="ar")


def _hr(db):
    from app.reports import build_hr_pdf
    return build_hr_pdf(db, date(2026, 11, 1), date(2026, 11, 30), language="ar")


def _payslip(db):
    from app.payslip import build_payslip_pdf
    run = db.scalar(select(PayrollRun))
    item = db.scalar(select(PayrollItem))
    return build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime.now(timezone.utc), language="ar")


BUILDERS = {"custom": _custom, "monthly": _monthly, "hr": _hr, "payslip": _payslip}


def _images(pdf: bytes) -> int:
    return len(re.findall(rb"/Subtype\s*/Image", pdf))


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_pdf_export_carries_the_logo(name):
    engine, factory = _factory()
    try:
        with factory() as db:
            assert _images(BUILDERS[name](db)) >= 1
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_pdf_export_has_no_image_when_slot_is_empty(name, monkeypatch):
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", None)
    engine, factory = _factory()
    try:
        with factory() as db:
            assert _images(BUILDERS[name](db)) == 0
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_pdf_logo_ignores_paths_outside_static(monkeypatch):
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", "/static/../main.py")
    assert print_layout.logo_file_path() is None
    assert print_layout.pdf_logo() == []
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", "/static/missing.png")
    assert print_layout.logo_file_path() is None


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
@pytest.mark.parametrize("path,fields", [("/forms/clearance/print", CLEARANCE), ("/forms/receipt/print", GOOD_RECEIPT)])
def test_print_forms_show_the_logo_on_both_sheets(forms_client, monkeypatch, language, path, fields):  # noqa: F811
    client = forms_client
    login(client)
    _linked_leaver(client, monkeypatch)
    client.cookies.set("my_hr_language", language)
    page = post(client, path, fields)
    assert page.status_code == 200
    # Both forms print as ONE sheet carrying both languages (Mo's choice), so each carries one letterhead. They used to
    # be two sheets with two logos.
    assert page.text.count(f'data-print-logo src="{BAND_LOGO_URL}"') == 1
    assert page.text.count('<section class="sheet"') == 1


def test_print_forms_show_no_logo_when_slot_is_empty(forms_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", None)
    monkeypatch.setattr(print_layout, "BAND_LOGO_URL", None)
    client = forms_client
    login(client)
    _linked_leaver(client, monkeypatch)
    page = post(client, "/forms/clearance/print", CLEARANCE)
    assert page.status_code == 200 and "data-print-logo" not in page.text

def test_a_missing_band_logo_file_leaves_no_empty_image(forms_client, monkeypatch):  # noqa: F811
    """Main, 5 Dec 2026 19:04: the band guarded on PRINT_LOGO_URL while its src came from band_logo_url(), so a missing
    file printed src="None". The guard now asks the helper that supplies the src."""
    monkeypatch.setattr(print_layout, "BAND_LOGO_URL", "/static/does-not-exist.png")
    client = forms_client
    login(client)
    _linked_leaver(client, monkeypatch)
    for path, fields in (("/forms/clearance/print", CLEARANCE), ("/forms/receipt/print", GOOD_RECEIPT)):
        page = post(client, path, fields)
        assert page.status_code == 200
        assert "data-print-logo" not in page.text and 'src="None"' not in page.text
    page = client.get("/forms/leave")
    assert page.status_code == 200 and "data-print-logo" not in page.text and 'src="None"' not in page.text


def test_the_reason_label_keeps_one_line_while_the_reason_wraps(forms_client, monkeypatch):  # noqa: F811
    """Main, 5 Dec 2026 19:04: with a long «other» reason the «آخر» label split over two lines."""
    client = forms_client
    login(client)
    _linked_leaver(client, monkeypatch)
    page = post(client, "/forms/clearance/print", {**CLEARANCE, "reason": "other", "reason_other": "سبب طويل بلا مسافات"})
    assert page.status_code == 200
    assert ".reason .l b { white-space: nowrap; flex: none; }" in page.text
    assert ".reason .l i { white-space: nowrap; flex: none; }" in page.text   # the Chinese label under it too
    assert ".reason .l bdi { min-width: 0; overflow-wrap: anywhere; word-break: break-word; }" in page.text

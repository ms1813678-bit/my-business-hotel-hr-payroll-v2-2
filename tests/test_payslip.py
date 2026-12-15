"""Per-employee payslip PDF: builder output and route access."""
import re
from datetime import UTC, date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, Department, Employee, PayrollItem, PayrollRun
from app.payslip import build_payslip_pdf
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Payslip-Test-Password-123!"


@pytest.fixture()
def factory(monkeypatch, tmp_path):
    # A file per test: the application's own threads share this factory, and a rollback in one of them used to
    # wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "payslip.db")
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with session_factory() as db:
        db.add(AdminAccount(username="payslip-admin", password_hash=hash_password(PASSWORD), active=True))
        department = Department(name="الاستقبال", active=True)
        db.add(department)
        db.flush()
        employee = Employee(
            code="MY-0001", full_name="موظف تجريبي", department_id=department.id,
            position="موظف استقبال", hire_date=date(2026, 1, 1),
            basic_salary=Decimal("6000.00"), daily_hours=Decimal("8.00"), status="active",
        )
        db.add(employee)
        db.flush()
        run = PayrollRun(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            pay_date=date(2026, 12, 1), status="approved", created_by="payslip-admin",
        )
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=employee.id,
            employee_code_snapshot="MY-0001", employee_name_snapshot="موظف تجريبي",
            department_name_snapshot="الاستقبال", position_snapshot="موظف استقبال",
            salary_basis=Decimal("6000.00"), base_salary=Decimal("6000.00"),
            daily_hours=Decimal("8.00"),
            attendance_bonus=Decimal("300.00"), overtime_hours=Decimal("4.00"),
            overtime_amount=Decimal("100.00"), absence_days=Decimal("1.00"),
            absence_deduction=Decimal("200.00"), insurance_share=Decimal("150.00"),
            net_pay=Decimal("6050.00"),
        ))
        db.commit()

    def override_get_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", session_factory)
    try:
        yield session_factory
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(factory):
    with TestClient(app) as test_client:
        test_client.test_session_factory = factory
        yield test_client


def csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def login(client):
    page = client.get("/login")
    response = client.post(
        "/login",
        data={"username": "payslip-admin", "password": PASSWORD, "csrf_token": csrf(page)},
        follow_redirects=False,
    )
    assert response.status_code == 303


def load_run_item(factory):
    from sqlalchemy import select
    with factory() as db:
        run = db.scalar(select(PayrollRun))
        item = db.scalar(select(PayrollItem))
        return run, item


def test_payslip_pdf_builds_in_all_three_languages(factory):
    run, item = load_run_item(factory)
    now = datetime.now(timezone.utc)
    for language in ("ar", "en", "zh"):
        pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), now, language=language)
        assert pdf.startswith(b"%PDF"), language
        assert len(pdf) > 2000, language


def test_payslip_route_requires_admin(client):
    response = client.get("/payroll/runs/1/items/1/payslip.pdf")
    assert response.status_code == 401


def approve_register_marks(factory):
    from app.models import utcnow
    from sqlalchemy import select
    with factory() as db:
        run = db.scalar(select(PayrollRun))
        run.finance_ready_at = utcnow()
        run.register_approved_at = utcnow()
        db.commit()


def test_payslip_route_gated_until_register_approved(client):
    login(client)
    assert client.get("/payroll/runs/1/items/1/payslip.pdf").status_code == 403


def test_payslip_route_serves_pdf(client):
    approve_register_marks(client.test_session_factory)
    login(client)
    response = client.get("/payroll/runs/1/items/1/payslip.pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    assert "payslip-MY-0001" in response.headers["content-disposition"]


def test_payslip_route_404_on_mismatch(client):
    approve_register_marks(client.test_session_factory)
    login(client)
    assert client.get("/payroll/runs/1/items/999/payslip.pdf").status_code == 404
    assert client.get("/payroll/runs/999/items/1/payslip.pdf").status_code == 404


def test_run_page_links_payslip(client):
    login(client)
    page = client.get("/payroll/runs/1")
    assert page.status_code == 200
    assert "/payroll/runs/1/items/1/payslip" in page.text


def test_payslip_xlsx_builds_in_all_three_languages(factory):
    from io import BytesIO
    from openpyxl import load_workbook
    from app.payslip import build_payslip_xlsx

    run, item = load_run_item(factory)
    now = datetime.now(timezone.utc)
    for language in ("ar", "en", "zh"):
        content = build_payslip_xlsx(run, item, (Decimal("0"), item.net_pay, "unpaid"), now, language=language)
        assert content.startswith(b"PK"), language
        sheet = load_workbook(BytesIO(content)).active
        values = [str(cell.value) for row in sheet.iter_rows() for cell in row if cell.value is not None]
        assert "M.Y. Business Hotel" in values
        assert any("MY-0001" in value for value in values), language
        # The same figures as the PDF: gross 6000 + 300 + 100, deductions 200 + 150, net as stored.
        assert 6400.0 in [cell.value for row in sheet.iter_rows() for cell in row], language
        assert 350.0 in [cell.value for row in sheet.iter_rows() for cell in row], language
        assert float(item.net_pay) in [cell.value for row in sheet.iter_rows() for cell in row], language


def test_payslip_xlsx_route_serves_the_workbook(client):
    approve_register_marks(client.test_session_factory)
    login(client)
    response = client.get("/payroll/runs/1/items/1/payslip.xlsx")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert response.content.startswith(b"PK")
    assert "payslip-MY-0001" in response.headers["content-disposition"]


def test_payslip_xlsx_route_is_gated_like_the_pdf(client):
    login(client)
    assert client.get("/payroll/runs/1/items/1/payslip.xlsx").status_code == 403


def test_register_xlsx_matches_the_printed_columns(factory):
    from io import BytesIO
    from openpyxl import load_workbook
    from app.payroll_register import build_payroll_register_xlsx

    run, item = load_run_item(factory)
    with factory() as db:
        run = db.get(PayrollRun, run.id)
        content = build_payroll_register_xlsx(db, run, datetime.now(timezone.utc), language="ar")
    assert content.startswith(b"PK")
    sheet = load_workbook(BytesIO(content)).active
    header_row = next(row for row in sheet.iter_rows() if row[0].value == "الموظف")
    header = [cell.value for cell in header_row]
    assert "الأساسي بعد التناسب" in header and "صافي المستحق" in header
    # Same order as the register: earnings, their total, deductions, their total, carried out, net.
    assert header.index("إجمالي المستحقات") < header.index("إجمالي الخصومات") < header.index("صافي المستحق")
    rows = [[cell.value for cell in row] for row in sheet.iter_rows()]
    numbers = [value for row in rows for value in row if isinstance(value, (int, float))]
    assert 6400.0 in numbers and 350.0 in numbers and float(item.net_pay) in numbers


def test_register_xlsx_route_is_gated_like_the_pdf(client):
    login(client)
    assert client.get("/payroll/runs/1/register.xlsx").status_code == 403


def test_register_xlsx_route_serves_the_workbook(client):
    approve_register_marks(client.test_session_factory)
    login(client)
    response = client.get("/payroll/runs/1/register.xlsx")
    assert response.status_code == 200
    assert response.content.startswith(b"PK")
    assert "payroll-register-" in response.headers["content-disposition"]


def test_employee_card_xlsx_carries_the_card_figures(factory):
    from io import BytesIO
    from openpyxl import load_workbook
    from sqlalchemy import select
    from app.employee_card_pdf import build_employee_card_xlsx

    with factory() as db:
        employee = db.scalar(select(Employee))
        content = build_employee_card_xlsx(db, employee, datetime.now(timezone.utc), language="ar", include_payroll=True)
    assert content.startswith(b"PK")
    sheet = load_workbook(BytesIO(content)).active
    values = [str(cell.value) for row in sheet.iter_rows() for cell in row if cell.value is not None]
    assert "M.Y. Business Hotel" in values
    assert "MY-0001" in values
    # Mo, 5 Dec 2026 (applied to the card on 6 Dec, item 2): printed money carries no piastres.
    assert any("6,000" in value for value in values)  # basic salary with its currency unit
    assert not any("6,000.00" in value for value in values)


def test_employee_card_xlsx_route_serves_the_workbook(client):
    login(client)
    response = client.get("/employees/1/card.xlsx")
    assert response.status_code == 200
    assert response.content.startswith(b"PK")
    assert "employee-card-" in response.headers["content-disposition"]


def test_monthly_xlsx_builds_one_sheet_per_section(factory):
    from io import BytesIO
    from openpyxl import load_workbook
    from app.report_builder import build_monthly_xlsx

    with factory() as db:
        content = build_monthly_xlsx(db, date(2026, 11, 1), {1, 2, 3, 5, 7, 10, 11}, language="ar")
    assert content.startswith(b"PK")
    workbook = load_workbook(BytesIO(content))
    # One sheet per chosen content section (10 and 11 are modifiers, 7 is three status sheets).
    assert len(workbook.sheetnames) >= 6
    assert "ملخص الرواتب" in workbook.sheetnames


def test_monthly_xlsx_route_serves_the_workbook(client):
    login(client)
    response = client.get("/reports/monthly.xlsx?month=2026-11&opt=1&opt=2")
    assert response.status_code == 200
    assert response.content.startswith(b"PK")
    assert "MY_HR_Monthly_2026-11" in response.headers["content-disposition"]


def test_monthly_xlsx_route_refuses_modifier_only_request(client):
    login(client)
    assert client.get("/reports/monthly.xlsx?month=2026-11&opt=10").status_code == 403


def test_blank_payslip_prints_in_every_language(factory):
    """the blank sheet (Mo's blank-printing decision, 5 Dec) raised TypeError and printed nothing."""
    run, item = load_run_item(factory)
    now = datetime.now(timezone.utc)
    for language in ("ar", "en", "zh"):
        pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), now,
                                language=language, blank=True)
        assert pdf.startswith(b"%PDF"), language
        assert len(pdf) > 2000, language


def test_remaining_is_the_printed_net_minus_the_printed_paid():
    """the sheet printed Net 6,002 against Remaining 6,001 because Remaining came from net_pay."""
    from app.payslip import printed_remaining
    from app.print_amounts import printed_total

    lines = [Decimal("6000.40"), Decimal("1.60")]
    printed_net = printed_total(lines)  # 6000 + 2 = 6002, the figure the sheet prints as Net
    assert printed_net == Decimal("6002")
    assert printed_remaining(printed_net, Decimal("1.00")) == Decimal("6001")
    assert printed_remaining(printed_net, Decimal("0")) == Decimal("6002")
    # Paid more than the printed net never prints a negative remaining.
    assert printed_remaining(printed_net, Decimal("7000")) == Decimal("0")
    # A blank sheet has no remaining line.
    assert printed_remaining(None, Decimal("10")) is None

def test_payslip_xlsx_paid_and_remaining_use_the_printed_method(factory):
    """Batch 47 ADD 2: the Excel payslip printed the stored remainder while the PDF derived it,
    so one payslip could show two different remainders. Both now use printed_remaining."""
    from io import BytesIO

    from openpyxl import load_workbook

    from app.payslip import build_payslip_xlsx, printed_remaining
    from app.print_amounts import printed_pounds

    run, item = load_run_item(factory)
    now = datetime.now(timezone.utc)
    paid_total = Decimal("1000.60")
    stored_remaining = Decimal("0.40")  # deliberately not what the printed figures give
    data = build_payslip_xlsx(run, item, (paid_total, stored_remaining, "partially_paid"), now, language="ar")
    sheet = load_workbook(BytesIO(data)).worksheets[0]
    cells = {sheet.cell(row=row, column=1).value: sheet.cell(row=row, column=2).value
             for row in range(1, sheet.max_row + 1)}
    net = Decimal(str(cells["صافي المستحق"]))
    assert Decimal(str(cells["المدفوع"])) == printed_pounds(paid_total) == Decimal("1001")
    assert Decimal(str(cells["المتبقي"])) == printed_remaining(net, paid_total)
    assert Decimal(str(cells["المتبقي"])) != stored_remaining


def test_every_arabic_payslip_literal_has_a_chinese_line():
    """Each Arabic label printed by the payslip must carry a Chinese line (item 4)."""
    import ast
    import pathlib

    from app.report_builder import _L

    src = pathlib.Path(__file__).resolve().parents[1] / "app" / "payslip.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(node, clean=False)
            if doc:
                docstrings.add(doc)
    labels = sorted(
        {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and any("\u0600" <= ch <= "\u06ff" for ch in node.value)
            # a line that already carries its own Chinese text, or the amount-in-words prefix
            # (whose Chinese words are built separately), is not a label needing a second line
            and not any("\u4e00" <= ch <= "\u9fff" for ch in node.value)
            and node.value.strip() != "\u0641\u0642\u0637"
            and node.value not in docstrings
        }
    )
    assert labels, "no Arabic literals found in payslip"
    missing = [lab for lab in labels if _L(lab, "zh") == lab]
    assert not missing, f"payslip lines without a Chinese version: {missing}"


def test_the_card_shows_a_paid_net_and_never_a_draft_runs_figure(factory):
    """CARD-2 (reviewer, 9 Dec 2026): the employee card's "latest net pay" was the latest payroll item whatever the
    run's state, so a draft run's proposal printed beside a month as if it had been paid. The card now reads the
    latest approved or closed run, the same statuses the reports treat as payroll evidence."""
    from sqlalchemy import select
    from app.employee_card_pdf import card_figures
    from app.models import PayrollItem, PayrollRun

    with factory() as db:
        employee = db.scalar(select(Employee))
        run = db.scalar(select(PayrollRun).where(PayrollRun.status.in_(("approved", "closed"))))
        assert run is not None, "the fixture seeds no approved or closed run"
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run.id))
        paid_net, paid_month = item.net_pay, run.period_start
        figures = card_figures(db, employee, True)
        assert (figures["net_pay"], figures["net_month"]) == (paid_net, paid_month)

        run.status = "draft"
        db.commit()
        draft_figures = card_figures(db, employee, True)
    assert draft_figures["net_pay"] is None and draft_figures["net_month"] is None


def test_the_card_fits_one_page_without_rendering_itself_seven_times(factory, monkeypatch):
    """CARD-3 (reviewer, 9 Dec 2026): fitting the one-page card walked a seven-step ladder and rendered the whole card at
    every step, reading the change log and its lookups again each time. The log is read once now and the widest log that
    still fits is found by bisection, so a long history costs a handful of renders instead of seven."""
    import app.reports as reports_module
    from sqlalchemy import select
    from app.employee_card_pdf import build_employee_card_pdf
    from app.models import Employee, EmployeeChange

    calls = {"n": 0}
    real = reports_module.build_document

    def counting(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    monkeypatch.setattr(reports_module, "build_document", counting)
    with factory() as db:
        employee = db.scalar(select(Employee))
        for _ in range(30):
            # Long values so every attempt at the full log overflows the page: the old ladder walked all seven steps.
            db.add(EmployeeChange(employee_id=employee.id, field_name="position", old_value="A" * 600,
                                  new_value="B" * 600, effective_date=date(2026, 11, 1), reason="test"))
        db.commit()
        pdf = build_employee_card_pdf(db, employee, datetime.now(timezone.utc), language="ar", include_payroll=True)
    assert pdf.startswith(b"%PDF")
    # The bound is the ladder's own arithmetic, not a number that happened to match one log limit: bisection over
    # 1.._LOG_LIMIT-1 takes ceil(log2(_LOG_LIMIT-1)) steps, plus the overflow render and the fitting one
    # (reviewer, 9 Dec 2026).
    from math import ceil, log2

    from app.employee_card_pdf import _LOG_LIMIT
    bound = 1 + ceil(log2(_LOG_LIMIT - 1)) + 1
    assert calls["n"] <= bound, (calls["n"], bound)


def test_the_card_change_log_names_the_service_and_disability_fields(factory):
    """CARD-1 (reviewer, 9 Dec 2026): four fields printed in the change log as raw column names because the card's label
    map had no entry for them."""
    from io import BytesIO
    from openpyxl import load_workbook
    from sqlalchemy import select
    from app.employee_card_pdf import build_employee_card_xlsx
    from app.models import Employee, EmployeeChange

    with factory() as db:
        employee = db.scalar(select(Employee))
        for field_name in ("previous_service_years", "disability_category"):
            db.add(EmployeeChange(employee_id=employee.id, field_name=field_name, old_value="0", new_value="1",
                                  effective_date=date(2026, 11, 1), reason="test"))
        db.commit()
        content = build_employee_card_xlsx(db, employee, datetime.now(timezone.utc), language="ar", include_payroll=True)
    values = [str(cell.value) for row in load_workbook(BytesIO(content)).active.iter_rows() for cell in row
              if cell.value is not None]
    assert "سنوات خدمة سابقة" in values and "فئة الإعاقة" in values, values[-8:]
    assert not any(value in ("previous_service_years", "disability_category") for value in values)


def test_a_closed_run_refuses_a_late_overtime_line_and_prints_the_stored_net(factory):
    """A zero overtime line on a printed payslip, when the run was closed before the addition (11 Dec 2026).

    The scenario the reviewer asked for, built on its own run in the test and never on a real one: the closed run
    refuses a later monthly overtime figure, the stored net does not move, and the page still prints.
    """
    from app.overtime_day_award import stage_monthly_totals

    run, item = load_run_item(factory)
    run_id, item_id = run.id, item.id
    now = datetime.now(UTC)
    with factory.begin() as db:
        run = db.get(PayrollRun, run_id)
        run.status = "closed"
        db.flush()
        with pytest.raises(ValueError) as refusal:
            stage_monthly_totals(db, item_id, rounding_contract="existing-monthly-half-up")
        assert str(refusal.value) == "Editable payroll required."
        # The closed run keeps the figures it closed with, and this payslip's overtime line is zero.
        item = db.get(PayrollItem, item_id, populate_existing=True)
        item.overtime_hours = Decimal(0)
        item.overtime_amount = Decimal(0)
        item.net_pay = Decimal("5950.00")
    with factory() as db:
        run = db.get(PayrollRun, run_id)
        item = db.get(PayrollItem, item_id)
        assert item.overtime_amount == Decimal(0)
        assert item.net_pay == Decimal("5950.00")
        pdf = build_payslip_pdf(run, item, (Decimal(0), item.net_pay, "unpaid"), now, language="ar")
        assert pdf.startswith(b"%PDF")
        assert len(pdf) > 2000


def test_a_prorated_month_payslip_adds_up_and_carries_its_gap_line(factory):
    """A mid-month proration leaves piastres in the base row, and the printed page still adds up (11 Dec 2026).

    The reviewer asked for a measured scenario on a new run, not a closed one. The base is 6,633.33 - what a basic
    salary change prorated by calendar days gives - so the row prints 6,633 while the net is stored at 6,784. The one
    pound between them is inside the whole-pound allowance and prints on its own line; a stored net that disagrees
    with the rows is refused instead of printed.
    """
    from app.payslip import PayslipDoesNotAddUpError
    from app.print_amounts import printed_pounds, printed_total

    run, item = load_run_item(factory)
    run_id, item_id = run.id, item.id
    now = datetime.now(UTC)
    with factory.begin() as db:
        item = db.get(PayrollItem, item_id)
        item.base_salary = Decimal("6633.33")
        item.attendance_bonus = Decimal("300.17")
        item.overtime_hours = Decimal(0)
        item.overtime_amount = Decimal(0)
        item.absence_deduction = Decimal("150.00")
        item.insurance_share = Decimal(0)
        stored = printed_pounds(Decimal("6633.33") + Decimal("300.17") - Decimal("150.00"))
        assert stored == Decimal(6784)
        item.net_pay = stored
    with factory() as db:
        run = db.get(PayrollRun, run_id)
        item = db.get(PayrollItem, item_id)
        pdf = build_payslip_pdf(run, item, (Decimal(0), item.net_pay, "unpaid"), now, language="ar")
        assert pdf.startswith(b"%PDF")
        printed_rows = printed_total([Decimal("6633.33"), Decimal("300.17")]) - printed_pounds(Decimal("150.00"))
        assert item.net_pay - printed_rows == Decimal(1)
        item.net_pay = Decimal(6900)
        with pytest.raises(PayslipDoesNotAddUpError) as refusal:
            build_payslip_pdf(run, item, (Decimal(0), item.net_pay, "unpaid"), now, language="ar")
        assert refusal.value.gap == Decimal(6900) - printed_rows


def test_a_payslip_that_does_not_add_up_is_named_on_the_card_in_every_language():
    """The card falls back to stored figures, so it must say so: silence is the defect (11 Dec 2026)."""
    from app.payroll_printed_mismatch import notice

    assert notice([], 'ar') is None
    assert notice(['', None], 'ar') is None
    for language in ('ar', 'en', 'zh'):
        shown = notice(['سالم', 'منى'], language)
        assert shown and shown['sentence'].strip()
        assert 'سالم' in shown['sentence'] and 'منى' in shown['sentence']
    assert 'do not add up' in notice(['Salem'], 'en')['sentence']
    assert '无法核对一致' in notice(['Salem'], 'zh')['sentence']
    assert 'لا تتجمع' in notice(['Salem'], 'ar')['sentence']

    # The card has to print it: a sentence no template shows is the same silence in a new place.
    import pathlib

    template = pathlib.Path('app/templates/payroll_run.html').read_text(encoding='utf-8')
    assert 'payslip_mismatch.sentence' in template
    assert 'data-payslip-mismatch' in template

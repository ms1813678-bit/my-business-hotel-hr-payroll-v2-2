"""Name-column width patch test (visual-acceptance fix list item 6): detail
tables give emp_name a 33mm floor, funded evenly by the other columns, and fall
back to equal widths when the floor would squeeze a column under 18mm. The
wiring test proves build_custom_pdf's main table routes through the helper.
"""
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from reportlab.lib.pagesizes import A4, landscape

import app.report_builder as rb
from app.db import Base
from app.models import Department, Employee, PayrollItem, PayrollRun
from app.report_builder import ReportSelection, _detail_col_widths

MM = 72 / 25.4
COLS = [("emp_name", "اسم الموظف", False), ("emp_code", "رقم الموظف", False)] + [
    (f"pay_{i}", "بند", True) for i in range(8)
]  # 10 columns -> narrow equal share on A4 landscape


def test_name_column_gets_floor_when_share_is_narrow():
    widths = _detail_col_widths(COLS, 640.0)  # equal share 64pt < 33mm
    assert abs(widths[0] - 33 * MM) < 0.01
    assert len(widths) == len(COLS)
    assert abs(sum(widths) - 640.0) < 0.01  # total preserved
    assert all(w >= 18 * MM for w in widths[1:])


def test_name_column_untouched_when_share_is_wide():
    widths = _detail_col_widths(COLS[:4], 640.0)  # share 160pt > 33mm
    assert widths == [160.0] * 4


def test_floor_yields_when_others_would_squeeze():
    cols = [(f"c{i}", "x", True) for i in range(29)] + [("emp_name", "اسم الموظف", False)]
    widths = _detail_col_widths(cols, 640.0)  # funding would drop others below 18mm
    assert widths == [640.0 / 30] * 30


def test_widths_never_exceed_the_available_width():
    """Whatever the column count, the widths add up to the available width and none is negative, so the table cannot
    run past the page frame (Main, 7 Dec 2026)."""
    for count in range(1, 31):
        cols = [("emp_name", "اسم الموظف", False)] + [(f"c{i}", "x", True) for i in range(count - 1)]
        widths = _detail_col_widths(cols, 777.19)
        assert abs(sum(widths) - 777.19) < 0.01
        assert all(w > 0 for w in widths)


def test_no_name_column_keeps_equal_widths():
    cols = [("pay_net", "صافي", True)] * 5
    assert _detail_col_widths(cols, 500.0) == [100.0] * 5


def test_monthly_pdf_main_table_uses_name_floor(monkeypatch):
    """Wiring: build_monthly_pdf's payroll-detail table (10 columns on A4
    landscape) must arrive at LongTable with the 33mm name floor, not equal
    widths (a call-site revert to equal widths fails this)."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="G8W قسم", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(
            code="G8W-0004", full_name="موظف اختبار عرض العمود الشهري G8W",
            department_id=dept.id, position="موظف", hire_date=date(2025, 1, 1),
            status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(emp)
        db.flush()
        run = PayrollRun(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            pay_date=date(2026, 12, 5), status="approved", created_by="g8w",
        )
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=emp.id,
            employee_name_snapshot=emp.full_name, employee_code_snapshot=emp.code,
            department_name_snapshot=dept.name, position_snapshot="موظف",
            salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
            daily_hours=Decimal("8"), net_pay=Decimal("6000"),
        ))
    captured = []
    import reportlab.platypus
    real_table = reportlab.platypus.LongTable

    def spy(rows, colWidths=None, **kwargs):
        captured.append(colWidths)
        return real_table(rows, colWidths=colWidths, **kwargs)

    monkeypatch.setattr(reportlab.platypus, "LongTable", spy)
    try:
        with factory() as db:
            rb.build_monthly_pdf(db, date(2026, 11, 1), {2}, language="ar")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    main = next(w for w in captured if w and len(w) == 10)
    assert abs(main[0] - 33 * MM) < 0.01
    assert all(w >= 18 * MM for w in main[1:])
    # Mutant guard: an equal-widths call site would give every column the
    # same share, which is below the floor on this 10-column A4 table.
    assert sum(main) / 10 < 33 * MM


def test_custom_pdf_main_table_uses_name_floor(monkeypatch):
    """Wiring: a narrow many-column table must arrive at LongTable with the
    33mm name floor, not equal widths (a call-site revert fails this).
    The other columns must still keep the 18mm minimum. The page is A4 landscape since batch 47, so the floor can only
    be funded while the rest stay at 18mm up to 10 columns; the case below is that width."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        dept = Department(name="G8W قسم", active=True)
        db.add(dept)
        db.flush()
        emp = Employee(
            code="G8W-0002", full_name="موظف اختبار عرض العمود G8W",
            department_id=dept.id, position="موظف", hire_date=date(2025, 1, 1),
            status="active", basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        )
        db.add(emp)
        db.flush()
        run = PayrollRun(
            period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
            pay_date=date(2026, 12, 5), status="approved", created_by="g8w",
        )
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=emp.id,
            employee_name_snapshot=emp.full_name, employee_code_snapshot=emp.code,
            department_name_snapshot=dept.name, position_snapshot="موظف",
            salary_basis=Decimal("6000"), base_salary=Decimal("6000"),
            daily_hours=Decimal("8"), net_pay=Decimal("6000"),
        ))
    captured = []
    import reportlab.platypus
    real_table = reportlab.platypus.LongTable

    def spy(rows, colWidths=None, **kwargs):
        captured.append(colWidths)
        return real_table(rows, colWidths=colWidths, **kwargs)

    monkeypatch.setattr(reportlab.platypus, "LongTable", spy)
    try:
        with factory() as db:
            selection = ReportSelection()
            selection.report_type = "payroll"
            selection.period_choice = "custom"
            selection.start_date = date(2026, 11, 1)
            selection.end_date = date(2026, 11, 30)
            selection.fields = [
                "emp_name", "emp_code", "emp_department", "emp_nationality",
                "emp_id_proof", "emp_hire_date", "pay_basic", "pay_allowances",
                "pay_deductions", "pay_advances",
            ]  # 10 columns on A4 landscape -> equal share ~72pt below the 33mm floor
            rb.build_custom_pdf(db, selection, language="ar")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
    main = max((w for w in captured if w and len(w) == 10 and sum(w) < 900), key=sum)  # the payroll detail table
    assert abs(main[0] - 33 * MM) < 0.01
    assert all(w >= 18 * MM for w in main[1:])
    # The table must sit inside the A4 landscape frame, not run past it (Main, 7 Dec 2026).
    assert sum(main) <= landscape(A4)[0] - 2 * 10 * MM

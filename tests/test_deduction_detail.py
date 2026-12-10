"""A deduction on the payroll run leads to its minutes, its rate and the arithmetic.

The financial manager saw 21.88 beside an employee and had nowhere to press: the card linked to the pay basis, the
payslip, the Excel and the allowance table, and the edit panel showed the same figure in a bare number box. The minutes
and the per-day price were already stored (the item's late_minutes and one PayrollItemDayRate row per charged day), so
the page prints the sum instead of asking for trust (Main, 10 Dec 2026).
"""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.deduction_detail import deduction_lines
from app.models import Department, Employee, PayrollItem, PayrollItemDayRate, PayrollRun


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    with sessionmaker(bind=engine, autoflush=False)() as session:
        session.add(Department(name="D", active=True))
        session.flush()
        session.add(Employee(code="MY-0014", full_name="Emp", department_id=1, position="Guard",
                             hire_date=date(2026, 10, 1), status="active",
                             basic_salary=Decimal("9000.00"), daily_hours=Decimal("8")))
        session.flush()
        run = PayrollRun(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
                         pay_date=date(2026, 11, 5), status="draft", created_by="t")
        session.add(run)
        session.flush()
        item = PayrollItem(payroll_run_id=run.id, employee_id=1, employee_code_snapshot="MY-0014",
                           employee_name_snapshot="Emp", department_name_snapshot="D",
                           position_snapshot="Guard", salary_basis=Decimal("9000.00"),
                           base_salary=Decimal("9000.00"), daily_hours=Decimal("8"), late_minutes=35,
                           lateness_deduction=Decimal("21.88"), net_pay=Decimal("0.00"))
        session.add(item)
        session.flush()
        session.add(PayrollItemDayRate(payroll_item_id=item.id, work_date=date(2026, 10, 7), kind="lateness",
                                       rate=Decimal("9000"), quantity=Decimal("35")))
        session.commit()
        yield session, item


def test_the_line_is_the_minutes_times_the_price_of_a_minute(db):
    session, item = db
    lines = deduction_lines(session, item, days_in_month=31, daily_hours=Decimal("8"))
    assert len(lines) == 1
    line = lines[0]
    assert line["kind"] == "lateness" and line["quantity"] == Decimal("35")
    # 9,000 / (8 x 30 x 60) = 0.625 a minute; 35 minutes = 21.875 -> 21.88, the figure the card and the payslip print.
    assert line["amount"] == Decimal("21.88")


def test_the_stored_deduction_and_the_lines_agree(db):
    session, item = db
    lines = deduction_lines(session, item, days_in_month=31, daily_hours=Decimal("8"))
    assert sum(line["amount"] for line in lines) == Decimal("21.88") == item.lateness_deduction


def test_the_page_is_reachable_from_the_run_card():
    import pathlib

    card = pathlib.Path("app/templates/payroll_run.html").read_text(encoding="utf-8")
    assert '/deduction-detail' in card
    from app.main import app

    paths = sorted(route.path for route in app.routes if hasattr(route, "path") and "deduction" in route.path)
    assert paths, [route.path for route in app.routes if hasattr(route, "path") and route.path.startswith("/payroll")][:20]

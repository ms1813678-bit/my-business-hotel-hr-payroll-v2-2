"""A deduction on the payroll run leads to its minutes, its rate and the arithmetic.

The financial manager saw 21.88 beside an employee and had nowhere to press: the card linked to the pay basis, the
payslip, the Excel and the allowance table, and the edit panel showed the same figure in a bare number box. The minutes
and the per-day price were already stored (the item's late_minutes and one PayrollItemDayRate row per charged day), so
the page prints the sum instead of asking for trust (10 Dec 2026).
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


# ---- the two defects the review measured on E-003 (10 Dec 2026) -------------------------------------------

def _item(lateness_stored, absence_stored=Decimal("0.00")):
    return PayrollItem(id=1, payroll_run_id=1, employee_id=1, employee_code_snapshot="E-003",
                       employee_name_snapshot="Emp", department_name_snapshot="D", position_snapshot="Guard",
                       salary_basis=Decimal("9000.00"), base_salary=Decimal("9000.00"), daily_hours=Decimal("8"),
                       lateness_deduction=lateness_stored, absence_deduction=absence_stored)


def _line(day, kind, minutes, amount):
    return {"work_date": date(2026, 11, day), "kind": kind, "quantity": Decimal(minutes),
            "rate": Decimal("9000"), "amount": Decimal(amount), "unit": "minutes"}


def test_the_early_departure_money_is_never_a_zero_beside_its_lines():
    """E-003: lateness lines 15.63, stored 22.57, early-departure lines 6.94, and the page printed 0.00 for early
    departure. The stored figure covers both, so the two are one block with one stored amount."""
    from app.deduction_detail import deduction_blocks
    lines = [_line(3, "lateness", "25", "15.63"), _line(7, "early_leave", "11", "6.94")]
    blocks = deduction_blocks(_item(Decimal("22.57")), lines)
    merged = blocks["lateness_and_early"]
    assert merged["stored"] == Decimal("22.57")
    assert merged["from_lines"] == Decimal("22.57")
    assert merged["parts"] == {"lateness": Decimal("25"), "early_leave": Decimal("11")}
    assert "early_leave" not in blocks                      # no block that carries a hard zero
    assert all(block["stored"] != 0 for block in blocks.values() if block["lines"])


def test_the_rounding_difference_is_its_own_number():
    """The lines round each day and the engine rounds the month: two 9-minute lates at 9,000 print 5.63 twice and the
    stored figure is 11.25. The page shows the piastre instead of leaving the manager to find it."""
    from app.deduction_detail import deduction_blocks
    lines = [_line(4, "lateness", "9", "5.63"), _line(5, "lateness", "9", "5.63")]
    merged = deduction_blocks(_item(Decimal("11.25")), lines)["lateness_and_early"]
    assert merged["from_lines"] == Decimal("11.26")
    assert merged["difference"] == Decimal("-0.01")


def test_the_page_prints_the_difference_line_and_the_merged_total():
    import pathlib
    page = pathlib.Path("app/templates/deduction_detail.html").read_text(encoding="utf-8")
    assert "فرق التقريب" in page and "data.difference" in page
    # Every block prints the figure stored for it, the merged lateness + early-departure block included, and there is
    # no separate early-leave stored figure to print a phantom zero from (11 Dec 2026: the footer that named the
    # merged figure is gone, the block still prints it).
    assert "data.stored" in page
    assert "kinds.early_leave.stored" not in page

"""Item 8أ (real PostgreSQL, synthetic data only): pin the three open report
bases exactly as the code behaves today, so Mo's pending decision flips a
named oracle instead of silently changing report output.

These tests decide nothing. Each one documents current behavior for one open
question the ledger lists under 8أ:

1. Staff-actions period basis: the report filters on the entry timestamp
   (StaffAction.created_at, Cairo calendar days), NOT on payroll_month or
   retroactive_for_month. An action entered in November whose money lands in
   October shows in the November report.
2. Advances display basis: the report filters on request_date, NOT on the
   deduction month (payroll_month); the deduction month is shown as its own
   column "شهر الخصم".
3. Department basis: payroll reports group an employee under the department
   name saved on that period's payroll item (snapshot), not the current
   department. Already pinned on SQLite by test_report_period_department.py;
   this is the same oracle on real PostgreSQL 16.

Runs only against a loopback PostgreSQL (the configured DATABASE_URL); skips
on SQLite so the general suite is unchanged.
"""
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.db import SessionLocal, engine
from app.models import (
    CAIRO_TZ,
    AdvanceRequest,
    Department,
    Employee,
    PayrollItem,
    PayrollRun,
    StaffAction,
)
from app.report_builder import ReportSelection, build_report

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql" or engine.url.host not in {"127.0.0.1", "localhost"},
    reason="8أ period-base oracles run on the real loopback PostgreSQL only",
)

CREATOR = "g8a-synthetic"


def _selection(report_type, start, end):
    return ReportSelection(
        report_type=report_type,
        period_choice="custom",
        start_date=start,
        end_date=end,
        employee_status="all",
    )


def _rows(result):
    return [row for group in result.groups for row in group["rows"]]


@pytest.fixture()
def synthetic():
    with SessionLocal() as db:
        reception = Department(name="G8A Reception", active=True)
        security = Department(name="G8A Security", active=True)
        db.add_all([reception, security])
        db.flush()
        employee = Employee(
            code="G8A-0001",
            full_name="G8A Synthetic Employee",
            department_id=reception.id,
            position="synthetic",
            hire_date=date(2025, 1, 1),
            status="active",
            basic_salary=Decimal("6000"),
            daily_hours=Decimal("8"),
        )
        db.add(employee)
        db.commit()
        ids = {"reception": reception.id, "security": security.id, "employee": employee.id}
    try:
        yield ids
    finally:
        with SessionLocal() as db:
            run_ids = db.scalars(
                select(PayrollRun.id).where(PayrollRun.created_by == CREATOR)
            ).all()
            if run_ids:
                db.execute(delete(PayrollItem).where(PayrollItem.payroll_run_id.in_(run_ids)))
                db.execute(delete(PayrollRun).where(PayrollRun.id.in_(run_ids)))
            db.execute(delete(StaffAction).where(StaffAction.created_by == CREATOR))
            db.execute(delete(AdvanceRequest).where(AdvanceRequest.created_by == CREATOR))
            db.execute(delete(Employee).where(Employee.code.like("G8A-%")))
            db.execute(delete(Department).where(Department.name.like("G8A %")))
            db.commit()


def test_staff_actions_period_follows_entry_created_at_not_payroll_month(synthetic):
    """Open basis 1 pinned: an action belongs to the month it was ENTERED in
    (created_at), even when its financial effect targets another month."""
    with SessionLocal() as db:
        db.add_all([
            StaffAction(
                employee_id=synthetic["employee"], kind="reward", category="general",
                title="G8A entered-Nov money-Oct", is_financial=True,
                amount=Decimal("111.00"), payroll_month=date(2026, 10, 1),
                reason="synthetic", status="approved", created_by=CREATOR,
                created_at=datetime(2026, 11, 10, 12, 0, tzinfo=CAIRO_TZ),
            ),
            StaffAction(
                employee_id=synthetic["employee"], kind="sanction", category="general",
                title="G8A entered-Oct money-Nov", is_financial=True,
                amount=Decimal("55.00"), payroll_month=date(2026, 11, 1),
                reason="synthetic", status="approved", created_by=CREATOR,
                created_at=datetime(2026, 10, 15, 12, 0, tzinfo=CAIRO_TZ),
            ),
        ])
        db.commit()
        november = build_report(db, _selection("staff_actions", date(2026, 11, 1), date(2026, 11, 30)))
        october = build_report(db, _selection("staff_actions", date(2026, 10, 1), date(2026, 10, 31)))
    nov_titles = {row["title"] for row in _rows(november)}
    oct_titles = {row["title"] for row in _rows(october)}
    assert "G8A entered-Nov money-Oct" in nov_titles
    assert "G8A entered-Oct money-Nov" not in nov_titles
    assert "G8A entered-Oct money-Nov" in oct_titles
    assert "G8A entered-Nov money-Oct" not in oct_titles


def test_staff_actions_period_boundary_is_cairo_midnight(synthetic):
    """Open basis 1 boundary: the period edge is Cairo midnight on the entry
    timestamp, inclusive of the last second of the end day."""
    with SessionLocal() as db:
        db.add_all([
            StaffAction(
                employee_id=synthetic["employee"], kind="reward", category="general",
                title="G8A boundary last second of November", is_financial=False,
                reason="synthetic", status="approved", created_by=CREATOR,
                created_at=datetime(2026, 11, 30, 23, 59, 59, tzinfo=CAIRO_TZ),
            ),
            StaffAction(
                employee_id=synthetic["employee"], kind="reward", category="general",
                title="G8A boundary first second of December", is_financial=False,
                reason="synthetic", status="approved", created_by=CREATOR,
                created_at=datetime(2026, 12, 1, 0, 0, 0, tzinfo=CAIRO_TZ),
            ),
        ])
        db.commit()
        november = build_report(db, _selection("staff_actions", date(2026, 11, 1), date(2026, 11, 30)))
        first_of_december = build_report(db, _selection("staff_actions", date(2026, 12, 1), date(2026, 12, 1)))
    nov_titles = {row["title"] for row in _rows(november)}
    dec_titles = {row["title"] for row in _rows(first_of_december)}
    assert "G8A boundary last second of November" in nov_titles
    assert "G8A boundary first second of December" not in nov_titles
    assert "G8A boundary first second of December" in dec_titles


def test_advances_period_follows_request_date_and_shows_deduction_month(synthetic):
    """Open basis 2 pinned: an advance belongs to the month it was REQUESTED
    in (request_date), even when it is deducted in a later month; the
    deduction month stays visible as the "شهر الخصم" column."""
    with SessionLocal() as db:
        db.add_all([
            AdvanceRequest(
                employee_id=synthetic["employee"], advance_type="regular",
                amount=Decimal("555.01"), salary_basis=Decimal("6000"),
                request_date=date(2026, 10, 20), payroll_month=date(2026, 11, 1),
                status="deducted", reason="synthetic", created_by=CREATOR,
            ),
            AdvanceRequest(
                employee_id=synthetic["employee"], advance_type="installment",
                amount=Decimal("666.02"), salary_basis=Decimal("6000"),
                request_date=date(2026, 11, 5), payroll_month=date(2026, 12, 1),
                status="approved", reason="synthetic", created_by=CREATOR,
            ),
        ])
        db.commit()
        november = build_report(db, _selection("advances", date(2026, 11, 1), date(2026, 11, 30)))
    rows = {row["amount"]: row for row in _rows(november)}
    assert Decimal("666.02") in rows
    assert Decimal("555.01") not in rows
    assert rows[Decimal("666.02")]["payroll_month"] == "12/2026"
    assert rows[Decimal("666.02")]["advance_type"] == "مقسطة"
    labels = [label for _key, label, _numeric in november.columns]
    assert "شهر الخصم" in labels


def test_payroll_report_groups_under_period_department_snapshot_on_pg(synthetic):
    """Open basis 3 pinned on real PostgreSQL: the payroll report groups an
    employee under the department saved on that period's payroll item, so a
    later transfer does not move the old month (same oracle as
    test_report_period_department.py on SQLite)."""
    with SessionLocal() as db:
        run = PayrollRun(
            period_start=date(2099, 1, 1), period_end=date(2099, 1, 31),
            pay_date=date(2099, 2, 1), status="closed", created_by=CREATOR,
        )
        db.add(run)
        db.flush()
        db.add(PayrollItem(
            payroll_run_id=run.id, employee_id=synthetic["employee"],
            employee_code_snapshot="G8A-0001", employee_name_snapshot="G8A Synthetic Employee",
            department_name_snapshot="G8A Reception", position_snapshot="synthetic",
            salary_basis=Decimal("6000"), base_salary=Decimal("6000"), daily_hours=Decimal("8"),
            net_pay=Decimal("6000"),
        ))
        db.commit()
        employee = db.get(Employee, synthetic["employee"])
        employee.department_id = synthetic["security"]
        db.commit()
        result = build_report(db, _selection("payroll", date(2099, 1, 1), date(2099, 1, 31)))
    groups = {group["department"]: [row["emp_code"] for row in group["rows"]] for group in result.groups}
    assert "G8A-0001" in groups.get("G8A Reception", [])
    assert "G8A-0001" not in groups.get("G8A Security", [])
    row = next(row for row in _rows(result) if row["emp_code"] == "G8A-0001")
    assert row["emp_department"] == "G8A Reception"


def test_staff_action_date_column_shows_the_cairo_calendar_day(synthetic):
    """A staff action entered at 22:30 UTC is 00:30 the NEXT day in Cairo, and the
    report already places it in that Cairo month; the date column must agree."""
    from datetime import timezone

    with SessionLocal() as db:
        db.add(StaffAction(
            employee_id=synthetic["employee"], kind="reward", category="general",
            title="G8A late-evening UTC entry", is_financial=False,
            reason="synthetic", status="approved", created_by=CREATOR,
            created_at=datetime(2026, 10, 31, 22, 30, tzinfo=timezone.utc),
        ))
        db.commit()
        november = build_report(db, _selection("staff_actions", date(2026, 11, 1), date(2026, 11, 30)))
    rows = [row for row in _rows(november) if row["title"] == "G8A late-evening UTC entry"]
    assert len(rows) == 1
    assert rows[0]["action_date"] == "01/11/2026"

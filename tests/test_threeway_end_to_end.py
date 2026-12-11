"""The whole weekly schedule chain through the screens: export a real week, fill it, return it, review the month.

Real PostgreSQL, because the schedule tables carry a Saturday CHECK that sqlite cannot build. Every row this file writes
belongs to two employees it creates and removes again. The payroll gate is covered by tests/test_payroll_threeway_gate.py,
which owns that seam; this file proves the file really travels and the review really reads it.
"""
import io
import re
import uuid
from datetime import date, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import delete, select

from app import schedule_return, schedule_workbook, threeway_adapter_schedule
from app import threeway_review_store as store
from app.db import SessionLocal
from app.main import app as main_app
from app.models import (AdminAccount, AdminSession, AttendanceDailyRecord, Department, Employee, EmployeeServicePeriod,
                        ScheduleCell, ScheduleWeek)
from app.security import hash_password

PASSWORD = "Synthetic-End-To-End-1500!"
WEEK = date(2026, 12, 5)          # Saturday
WEEK_END = date(2026, 12, 11)     # Friday
MONTH_START, MONTH_END = date(2026, 12, 1), date(2026, 12, 31)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, response.text[:300]
    return match.group(1)


@pytest.fixture()
def chain(monkeypatch):
    tag = uuid.uuid4().hex[:8]
    created_department = False
    with SessionLocal() as db:
        department = db.scalar(select(Department).where(Department.name == "Housekeeping"))
        if department is None:
            department = Department(name="Housekeeping", name_en="Housekeeping", active=True)
            db.add(department)
            db.flush()
            created_department = True
        department_id = department.id
        employees = []
        for n in (1, 2):
            employee = Employee(code=f"E2E{tag}{n}", full_name=f"End To End {n}", department_id=department_id,
                                position="Room Attendant", hire_date=date(2024, 1, 1), status="active",
                                basic_salary=5000, daily_hours=8)
            db.add(employee)
            db.flush()
            employees.append(employee.id)
        account = AdminAccount(username="e2e-" + tag, password_hash=hash_password(PASSWORD), active=True,
                               role="system_admin")
        db.add(account)
        db.flush()
        account_id, username = account.id, account.username
        db.execute(delete(ScheduleWeek).where(ScheduleWeek.department_id == department_id,
                                              ScheduleWeek.week_start == WEEK))
        db.commit()

    monkeypatch.setattr(main_app, "send_login_alert", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(main_app, "send_telegram_login_event", lambda *a, **k: None, raising=False)

    from fastapi.testclient import TestClient
    with TestClient(main_app) as client:
        client.chain = dict(department_id=department_id, employees=employees, username=username, codes=[
            f"E2E{tag}1", f"E2E{tag}2"])
        yield client

    with SessionLocal() as db:
        weeks = list(db.scalars(select(ScheduleWeek.id).where(ScheduleWeek.department_id == department_id,
                                                             ScheduleWeek.week_start == WEEK)).all())
        if weeks:
            db.execute(delete(ScheduleCell).where(ScheduleCell.week_id.in_(weeks)))
            db.execute(delete(ScheduleWeek).where(ScheduleWeek.id.in_(weeks)))
        for model in (AttendanceDailyRecord, EmployeeServicePeriod):
            db.execute(delete(model).where(model.employee_id.in_(employees)))
        db.execute(delete(Employee).where(Employee.id.in_(employees)))
        if created_department:
            db.execute(delete(Department).where(Department.id == department_id))
        db.execute(delete(AdminSession).where(AdminSession.admin_account_id == account_id))
        account = db.get(AdminAccount, account_id)
        if account is not None:
            account.active = False
        db.commit()


def login(client):
    page = client.get("/login")
    response = client.post("/login", data={"username": client.chain["username"], "password": PASSWORD,
                                           "csrf_token": csrf(page)}, follow_redirects=False)
    assert response.status_code == 303, response.text


def filled_week(payload, employee_ids):
    """Fill the exported file the way the department manager would: a shift start, or OFF on the rest day."""
    workbook = load_workbook(io.BytesIO(payload))
    sheet = workbook[schedule_workbook.SCHEDULE_SHEET]
    for n, _employee in enumerate(employee_ids):
        for day in range(7):
            sheet.cell(schedule_workbook.FIRST_EMPLOYEE_ROW + n, schedule_workbook.FIRST_DAY_COLUMN + day).value = (
                "OFF" if day == 5 else ("08:00" if (day + n) % 2 == 0 else "16:00"))
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_a_week_travels_from_the_screen_to_the_review(chain):
    client = chain
    login(client)
    department_id = client.chain["department_id"]

    screen = client.get("/schedules?month=2026-12")
    assert screen.status_code == 200

    exported = client.post("/schedules/export",
                           data={"department_id": str(department_id), "week_start": WEEK.isoformat(),
                                 "csrf_token": csrf(screen)}, follow_redirects=False)
    assert exported.status_code == 200, exported.text[:400]
    assert exported.headers["content-type"] == XLSX
    manifest = schedule_workbook.read_week_manifest(exported.content)
    assert manifest.week_start == WEEK and manifest.department_id == department_id
    assert set(client.chain["employees"]) <= set(manifest.employee_ids)

    returned = client.post("/schedules/return", data={"csrf_token": csrf(client.get("/schedules?month=2026-12"))},
                           files={"workbook": ("week.xlsx", filled_week(exported.content, manifest.employee_ids),
                                               XLSX)}, follow_redirects=False)
    assert returned.status_code == 303, returned.text[:800]
    assert "stored=1" in returned.headers["location"], returned.headers["location"]

    with SessionLocal() as db:
        week = db.scalar(select(ScheduleWeek).where(ScheduleWeek.department_id == department_id,
                                                    ScheduleWeek.week_start == WEEK))
        assert (week.export_id, week.status) == (manifest.export_id, "returned")
        assert len(schedule_return.week_cells(db, WEEK, WEEK_END)) == 7 * len(client.chain["employees"])
        facts = threeway_adapter_schedule.weekly_facts_for_month(db, WEEK, WEEK_END)
        assert set(facts) == {(employee, WEEK + timedelta(days=day))
                              for employee in client.chain["employees"] for day in range(7)}

    ran = client.post("/attendance/threeway-review/run",
                      data={"year": "2026", "month": "12",
                            "csrf_token": csrf(client.get("/attendance/threeway-review?year=2026&month=12"))},
                      follow_redirects=False)
    assert ran.status_code == 303 and "done=run" in ran.headers["location"], ran.headers["location"]

    with SessionLocal() as db:
        listed = store.list_review_days(db, period_start=MONTH_START, period_end=MONTH_END)
        mine = [item for item in listed if item["employee_code"] in client.chain["codes"]]
        # 12 days differ across the sources and 2 more were matched but could not be approved. Those 2 are listed too,
        # with the writer's own refusal as their reason, so the open count and the list carry the same days.
        assert len(mine) == 14, [(item["employee_code"], item["date"]) for item in mine]
        assert all(item["issues"] for item in mine), "every listed day carries its reason and difference"
        skipped = [item for item in mine
                   if any(issue["code"] in store.LISTABLE_SKIP_REASONS for issue in item["issues"])]
        assert len(skipped) == 2, [(item["employee_code"], item["date"], item["issues"]) for item in skipped]
        summary = store.last_run(db, MONTH_START, MONTH_END)
        assert summary["skipped"] == 2 and sum(summary["skip_reasons"].values()) == 2
        listed_skip_codes = {issue["code"] for item in skipped for issue in item["issues"]
                            if issue["code"] in store.LISTABLE_SKIP_REASONS}
        assert listed_skip_codes == set(summary["skip_reasons"]), (listed_skip_codes, summary["skip_reasons"])
        # The open count is the list's own count: a skipped day is open, so it is never invisible to the gate.
        assert store.open_item_count(db, MONTH_START, MONTH_END) >= len(mine)

    review = client.get("/attendance/threeway-review?year=2026&month=12")
    assert review.status_code == 200
    for code in client.chain["codes"]:
        assert code in review.text

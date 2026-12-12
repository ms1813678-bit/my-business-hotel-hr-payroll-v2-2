"""Walk one payroll month to a printed payslip on an acceptance database, through the app's own routes.

The hotel's journey, in its own order: the two attendance source files, the monthly reconciliation, the department
file, HR's decision on every open day, the month approval, the payroll run, its approval, sending it to finance,
finance's approval of the register, then the payslip. Every step is an HTTP request against the real route. When a
gate refuses, the refusal is printed verbatim and the script exits non-zero: a refusal names what is missing, and
guessing around it would make the walk worthless.

One command, from an empty database that is already migrated to `head`:

    python scripts/acceptance_journey.py --database-url postgresql+psycopg://.../acc_test

It prepares what the walk needs if it is not there (a Front Desk department, the active Security department the
reconciliation requires, employee MY-0001 with a service period, the hr-admin and finance-admin accounts, and the
supported acceptance seed), then walks the month. It refuses to touch a database whose name carries no test marker,
and it never writes into a production name. Synthetic data only.
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys
from datetime import date, time
from decimal import Decimal
from pathlib import Path

# The app is imported from this checkout whatever directory the walk is started in, and its static and media paths are
# relative to the repository root, so both are set before anything imports the app.
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
os.chdir(REPO_ROOT)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PASSWORD = "Acceptance-Password-123!"
START, END = date(2026, 11, 1), date(2026, 11, 30)
MONTH = "2026-11"
PAYSLIP_OUT = Path("/downloads/payslip.pdf")

# The screens print the refusal in their own element; these are the shapes the walk's routes use.
_REFUSAL_PATTERNS = (
    re.compile(r"تعذر الاستيراد:</strong>\s*([^<]+)"),
    re.compile(r'"detail"\s*:\s*"([^"]+)"'),
    re.compile(r'class="[^"]*(?:alert|error)[^"]*"[^>]*>(.*?)</', re.DOTALL),
)


def visible_text(html: str) -> str:
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def refusal_of(response) -> str:
    body = response.text or ""
    for pattern in _REFUSAL_PATTERNS:
        found = pattern.search(body)
        if found:
            return re.sub(r"\s+", " ", found.group(1)).strip()[:400]
    return visible_text(body)[:400] or "(empty body)"


class Step:
    """One request in the walk: prints its number, path and status, and stops with the refusal on anything else."""

    def __init__(self) -> None:
        self.number = 0

    def ok(self, label: str, response, *, allowed=(200, 303)):
        self.number += 1
        where = response.request.url.path if getattr(response, "request", None) is not None else label
        if response.status_code not in allowed:
            print(f"step {self.number} FAILED: {label} -> {where} -> {response.status_code}")
            print(f"  refusal: {refusal_of(response)}")
            sys.exit(1)
        print(f"step {self.number} ok: {label} -> {response.status_code}")
        return response


def csrf(response) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    if not match:
        print(f"no csrf token on {response.request.url.path} ({response.status_code})")
        print(f"  page: {visible_text(response.text)[:300]}")
        sys.exit(1)
    return match.group(1)


def prepare(database_url: str) -> None:
    """Create what the walk needs when the database is empty, using the app's own models and the supported seeder."""
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import AdminAccount, Department, Employee, EmployeeServicePeriod
    from app.security import hash_password
    from scripts.seed_acceptance_data import seed

    with SessionLocal.begin() as db:
        department = db.scalar(select(Department).where(Department.name == "Front Desk"))
        if department is None:
            department = Department(name="Front Desk", name_en="Front Desk", active=True)
            db.add(department)
            db.flush()
            print("prepared: department Front Desk")
        if db.scalar(select(Department).where(Department.name == "Security")) is None:
            db.add(Department(name="Security", name_en="Security", active=True))
            print("prepared: department Security (the reconciliation refuses without one)")
        employee = db.scalar(select(Employee).where(Employee.code == "MY-0001"))
        if employee is None:
            employee = Employee(code="MY-0001", full_name="Synthetic One", department_id=department.id,
                                position="Receptionist", hire_date=date(2025, 1, 1), status="active",
                                basic_salary=Decimal(5000), daily_hours=Decimal(8))
            db.add(employee)
            db.flush()
            print("prepared: employee MY-0001")
        if db.scalar(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == employee.id)) is None:
            db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2025, 1, 1), end_date=None))
            print("prepared: service period for MY-0001")
        for username, role in (("hr-admin", "system_admin"), ("finance-admin", "finance")):
            if db.scalar(select(AdminAccount).where(AdminAccount.username == username)) is None:
                db.add(AdminAccount(username=username, password_hash=hash_password(PASSWORD), active=True, role=role))
                print(f"prepared: account {username} ({role})")
    try:
        summary = seed(database_url, START, {**os.environ, "MYHOTEL_ACCEPTANCE_SEED": "1"})
    except (ValueError, SystemExit) as refusal:
        print(f"preparation refused: {refusal}")
        print("  The walk needs an acceptance database with no closed payroll for the month. Point it at a fresh one.")
        sys.exit(1)
    print(f"prepared: seed for {summary['month']} -> {summary['leave_register_rows']} leave rows, "
          f"{summary['openings_confirmed']} opening(s) confirmed, {summary['insurance_entries']} insurance entrie(s)")


def program_report() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sheet1"
    sheet.append(["AC-No.", "Name", "Date", "Clock In", "Clock Out"])
    for day in range(1, 31):
        current = date(START.year, START.month, day)
        if current.weekday() == 4:
            continue          # Friday is the weekly rest
        sheet.append(["MY-0001", "Synthetic One", current, time(8, 0), time(16, 0)])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def fingerprint_report() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Att.log report"
    sheet.append(["Attendance Record Report"])
    sheet.append(["Stat.Date:", "2026-11-01 ~ 2026-11-30"])
    sheet.append(["Att. Time", None, "2026-11-01 ~ 2026-11-30"])
    sheet.append(list(range(1, 31)))
    sheet.append(["ID:", None, "MY-0001", None, None, None, None, None, "Name:", None, "Synthetic One"])
    sheet.append([None] + [None if date(START.year, START.month, day).weekday() == 4 else "08:00 16:00"
                           for day in range(1, 31)])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def filled_department(payload: bytes) -> bytes:
    """A month of codes the way the department manager writes them: weekly rest on Friday, present otherwise."""
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(payload))
    sheet = workbook["التسجيل اليومي"]
    for day in range(1, 31):
        current = date(START.year, START.month, day)
        sheet.cell(7, 2 + day).value = "W" if current.weekday() == 4 else "P"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def walk() -> int:
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.main import app
    from app.models import (
        AttendanceDailyRecord,
        AttendanceImportBatch,
        AttendanceMonth,
        Department,
        LeaveOpeningSelection,
        PayrollItem,
        PayrollRun,
    )

    step = Step()
    with SessionLocal() as db:
        existing = db.scalar(select(PayrollRun).where(PayrollRun.period_start == START))
    if existing is not None:
        print(f"refused: this database already holds payroll run {existing.id} for {MONTH} ({existing.status}).")
        print("  The walk starts from a month that has not been paid; point it at a fresh acceptance database.")
        sys.exit(1)
    with TestClient(app) as client:
        def login(username: str) -> None:
            step.ok(f"login {username}", client.post(
                "/login", data={"username": username, "password": PASSWORD, "csrf_token": csrf(client.get("/login"))},
                follow_redirects=False))

        login("hr-admin")

        # 1. the two source files
        for kind, payload, name in (("program_report", program_report(), "program-2026-11.xlsx"),
                                    ("fingerprint", fingerprint_report(), "fingerprint-2026-11.xlsx")):
            step.ok(f"import {kind}", client.post(
                "/attendance/import", data={"source_type": kind, "csrf_token": csrf(client.get("/attendance/import"))},
                files={"file": (name, payload, XLSX)}, follow_redirects=False))

        with SessionLocal() as db:
            batches = {row.source_type: row.id for row in db.scalars(
                select(AttendanceImportBatch).where(AttendanceImportBatch.period_start == START)).all()}
        missing = {"program_report", "fingerprint"} - set(batches)
        if missing:
            print(f"step 2 FAILED: the import recorded no batch for {sorted(missing)}")
            sys.exit(1)

        # 2. the monthly reconciliation
        step.ok("reconcile the month", client.post(
            "/attendance/reconcile",
            data={"program_batch_id": str(batches["program_report"]),
                  "fingerprint_batch_id": str(batches["fingerprint"]),
                  "period_start": START.isoformat(), "period_end": END.isoformat(),
                  "csrf_token": csrf(client.get("/attendance/import"))}, follow_redirects=False))
        with SessionLocal() as db:
            month = db.scalar(select(AttendanceMonth).where(AttendanceMonth.period_start == START))
            if month is None:
                print("step 2 FAILED: the reconciliation recorded no month")
                sys.exit(1)
            month_id = month.id

        # 3. the department file: export, fill, return, import
        with SessionLocal() as db:
            selection = db.scalars(select(LeaveOpeningSelection)).first()
            department_id = db.scalar(select(Department.id).where(Department.name == "Front Desk"))
        if selection is None or department_id is None:
            print("step 3 FAILED: no confirmed opening selection or no Front Desk department to export for")
            sys.exit(1)
        form = {"month": MONTH, "department_id": str(department_id), "selection_ids": selection.id,
                "csrf_token": csrf(client.get("/leave/departments"))}
        for month_number in range(1, START.month + 1):
            form[f"age_{START.year}-{month_number:02d}-01"] = f"{START.year}-{month_number:02d}-01"
        exported = step.ok("export the department workbook",
                           client.post("/leave/departments/export", data=form, follow_redirects=False))
        reference = re.search(r'department-([0-9a-f]{64})\.xlsx', exported.headers.get("content-disposition", ""))
        if not reference:
            print("step 3 FAILED: the export named no export id")
            sys.exit(1)
        returned = step.ok("return the filled workbook", client.post(
            "/leave/departments/return",
            data={"export_id": reference.group(1), "csrf_token": csrf(client.get("/leave/departments"))},
            files={"workbook": ("dept.xlsx", filled_department(exported.content), XLSX)}, follow_redirects=False))
        receipt = re.search(r"receipt=(\d+)", returned.headers.get("location", ""))
        if not receipt:
            print(f"step 3 FAILED: the return saved no receipt ({returned.headers.get('location')})")
            sys.exit(1)
        step.ok("import the returned file", client.post(
            f"/leave/departments/receipts/{receipt.group(1)}/import",
            data={"csrf_token": csrf(client.get("/leave/departments"))}, follow_redirects=False))

        # 4. HR's decision on every open day
        with SessionLocal() as db:
            open_ids = [row.id for row in db.scalars(select(AttendanceDailyRecord).where(
                AttendanceDailyRecord.work_date >= START, AttendanceDailyRecord.work_date <= END,
                AttendanceDailyRecord.status.in_(("needs_review", "ready_for_review")))).all()]
        print(f"open days to decide: {len(open_ids)}")
        for record_id in open_ids:
            step.ok(f"decide open day {record_id}", client.post(
                f"/leave/departments/review/{record_id}/resolve",
                data={"code": "PRESENT", "reason": "Acceptance walk: the department file marks the day present",
                      "clock_in": f"{START.isoformat()}T08:00:00", "clock_out": f"{START.isoformat()}T16:00:00",
                      "csrf_token": csrf(client.get("/leave/departments"))}, follow_redirects=False))

        # 5. close the month
        step.ok("approve the month", client.post(
            f"/attendance/months/{month_id}/approve",
            data={"reason": "Acceptance walk", "coverage_confirmed": "1",
                  "csrf_token": csrf(client.get("/attendance/months"))}, follow_redirects=False))

        # 6. the payroll run, its approval, and sending it to finance
        created = step.ok("create the payroll run", client.post(
            "/payroll", data={"year": str(START.year), "month": str(START.month), "threeway_ack": "1",
                              "csrf_token": csrf(client.get("/payroll"))}, follow_redirects=False))
        run_id = re.search(r"/payroll/runs/(\d+)", created.headers.get("location", ""))
        if not run_id:
            with SessionLocal() as db:
                run = db.scalar(select(PayrollRun).where(PayrollRun.period_start == START))
            if run is None:
                print(f"step 6 FAILED: no run was created ({created.headers.get('location')})")
                sys.exit(1)
            run_id_value = run.id
        else:
            run_id_value = int(run_id.group(1))
        step.ok("approve the run", client.post(
            f"/payroll/runs/{run_id_value}/approve",
            data={"reason": "Acceptance walk", "csrf_token": csrf(client.get(f"/payroll/runs/{run_id_value}"))},
            follow_redirects=False))
        step.ok("send the run to finance", client.post(
            f"/payroll/runs/{run_id_value}/send-to-finance",
            data={"csrf_token": csrf(client.get(f"/payroll/runs/{run_id_value}"))}, follow_redirects=False))

        # 7. finance approves the register
        client.post("/logout", data={"csrf_token": "x"}, follow_redirects=False)
        login("finance-admin")
        step.ok("finance approves the register", client.post(
            f"/payroll/runs/{run_id_value}/register-approve",
            data={"csrf_token": csrf(client.get(f"/payroll/runs/{run_id_value}"))}, follow_redirects=False))

        # 8. the payslip
        with SessionLocal() as db:
            item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id_value))
            run_status = db.scalar(select(PayrollRun.status).where(PayrollRun.id == run_id_value))
            approved_days = db.scalar(select(func.count()).select_from(AttendanceDailyRecord).where(
                AttendanceDailyRecord.status == "approved"))
        if item is None:
            print("step 8 FAILED: the run has no payroll item")
            sys.exit(1)
        payslip = step.ok("print the payslip", client.get(
            f"/payroll/runs/{run_id_value}/items/{item.id}/payslip.pdf"), allowed=(200,))
        PAYSLIP_OUT.write_bytes(payslip.content)
        print(f"run {run_id_value} is {run_status}; approved days {approved_days}; "
              f"net {item.net_pay}; base {item.base_salary}")
        print(f"payslip written to {PAYSLIP_OUT} ({len(payslip.content)} bytes)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""),
                        help="the acceptance database; its name must carry a test marker")
    args = parser.parse_args(argv)
    if not args.database_url:
        print("Refusing: no database url (--database-url or DATABASE_URL).")
        return 2
    os.environ["DATABASE_URL"] = args.database_url
    os.environ.setdefault("SESSION_SECRET", "x0123456789abcdef0123456789abcdef")
    os.environ.setdefault("APP_ENV", "test")
    os.environ["MYHOTEL_ACCEPTANCE_SEED"] = "1"

    from scripts.seed_acceptance_data import refuse_unless_test_database

    name = refuse_unless_test_database(args.database_url, os.environ)
    print(f"acceptance database: {name}")
    prepare(args.database_url)
    return walk()


if __name__ == "__main__":
    raise SystemExit(main())

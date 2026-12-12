"""Walk one payroll month to a printed payslip on an acceptance database, through the app's own routes.

The hotel's journey, in its own order: the two attendance source files, the monthly reconciliation, the department
file, HR's decision on every open day, the month approval, the payroll run, its approval, sending it to finance,
finance's approval of the register, then the payslip. Every step is an HTTP request against the real route; nothing is
written into the database to skip a gate. When a gate refuses, the refusal is the answer - it names what is missing.

Run it against a database whose name carries a test marker, seeded with the supported seeder:

    MYHOTEL_ACCEPTANCE_SEED=1 DATABASE_URL=postgresql+psycopg://.../myhotel_acceptance \
        python scripts/seed_acceptance_data.py --month 2026-11
    DATABASE_URL=postgresql+psycopg://.../myhotel_acceptance python scripts/acceptance_journey.py

It needs one employee MY-0001 in a "Front Desk" department, an active "Security" department (the reconciliation
refuses without one), and the accounts hr-admin and finance-admin. Synthetic data only.
"""
"""The month, in the order a hotel does it: two source files, reconciliation, department file, day decisions,
month approval, payroll run, finance register approval, payslip."""
import io
import re
import sys
from datetime import date, time

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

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

PW = "Acceptance-Password-123!"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
START, END = date(2026, 11, 1), date(2026, 11, 30)

def csrf(r):
    m = re.search(r'name="csrf_token" value="([^"]+)"', r.text)
    assert m, r.text[:300]
    return m.group(1)

def login(c, user):
    r = c.post("/login", data={"username": user, "password": PW, "csrf_token": csrf(c.get("/login"))},
               follow_redirects=False)
    print("login", user, r.status_code)
    assert r.status_code == 303

def program_report():
    wb = Workbook(); ws = wb.active; ws.title = "Sheet1"
    ws.append(["AC-No.", "Name", "Date", "Clock In", "Clock Out"])
    for day in range(1, 31):
        d = date(2026, 11, day)
        if d.weekday() == 4:
            continue
        ws.append(["MY-0001", "Synthetic One", d, time(8, 0), time(16, 0)])
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()

def fingerprint_report():
    wb = Workbook(); ws = wb.active; ws.title = "Att.log report"
    ws.append(["Attendance Record Report"])
    ws.append(["Stat.Date:", "2026-11-01 ~ 2026-11-30"])
    ws.append(["Att. Time", None, "2026-11-01 ~ 2026-11-30"])
    ws.append(list(range(1, 31)))
    ws.append(["ID:", None, "MY-0001", None, None, None, None, None, "Name:", None, "Synthetic One"])
    row = [None]
    for day in range(1, 31):
        row.append(None if date(2026, 11, day).weekday() == 4 else "08:00 16:00")
    ws.append(row)
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()

def filled_department(payload):
    wb = load_workbook(io.BytesIO(payload)); ws = wb["التسجيل اليومي"]
    for day in range(1, 31):
        ws.cell(7, 2 + day).value = "W" if date(2026, 11, day).weekday() == 4 else "P"
    buf = io.BytesIO(); wb.save(buf); return buf.getvalue()

with TestClient(app) as c:
    login(c, "hr-admin")
    for kind, payload, name in (("program_report", program_report(), "program-2026-11.xlsx"),
                                ("fingerprint", fingerprint_report(), "fingerprint-2026-11.xlsx")):
        out = c.post("/attendance/import", data={"source_type": kind, "csrf_token": csrf(c.get("/attendance/import"))},
                     files={"file": (name, payload, XLSX)}, follow_redirects=False)
        print("import", kind, out.status_code)
    with SessionLocal() as db:
        ids = {b.source_type: b.id for b in db.scalars(select(AttendanceImportBatch).where(
            AttendanceImportBatch.period_start == START)).all()}
    rec = c.post("/attendance/reconcile",
                 data={"program_batch_id": str(ids["program_report"]), "fingerprint_batch_id": str(ids["fingerprint"]),
                       "period_start": "2026-11-01",
                       "period_end": "2026-11-30", "csrf_token": csrf(c.get("/attendance/import"))},
                 follow_redirects=False)
    print("reconcile:", rec.status_code)
    with SessionLocal() as db:
        month = db.scalar(select(AttendanceMonth).where(AttendanceMonth.period_start == START))
        print("month:", None if month is None else (month.id, month.status))
        if month is None:
            sys.exit("no month")
        month_id = month.id

    # the department file for the same month
    with SessionLocal() as db:
        sel = db.scalars(select(LeaveOpeningSelection)).first().id
    with SessionLocal() as db:
        department_id = db.scalar(select(Department.id).where(Department.name == "Front Desk"))
    data = {"month": "2026-11", "department_id": str(department_id), "selection_ids": sel}
    for m in range(1, 12):
        data[f"age_2026-{m:02d}-01"] = f"2026-{m:02d}-01"
    data["csrf_token"] = csrf(c.get("/leave/departments"))
    exp = c.post("/leave/departments/export", data=data, follow_redirects=False)
    export_id = re.search(r'department-([0-9a-f]{64})\.xlsx', exp.headers.get("content-disposition", ""))
    assert export_id, exp.status_code
    ret = c.post("/leave/departments/return",
                 data={"export_id": export_id.group(1), "csrf_token": csrf(c.get("/leave/departments"))},
                 files={"workbook": ("dept.xlsx", filled_department(exp.content), XLSX)}, follow_redirects=False)
    receipt = re.search(r'receipt=(\d+)', ret.headers.get("location", ""))
    print("return:", ret.status_code, ret.headers.get("location"))
    assert receipt
    imp = c.post(f"/leave/departments/receipts/{receipt.group(1)}/import",
                 data={"csrf_token": csrf(c.get("/leave/departments"))}, follow_redirects=False)
    print("department import:", imp.status_code, imp.headers.get("location"))

    # every open day gets HR's decision
    with SessionLocal() as db:
        open_ids = [r.id for r in db.scalars(select(AttendanceDailyRecord).where(
            AttendanceDailyRecord.work_date >= START, AttendanceDailyRecord.work_date <= END,
            AttendanceDailyRecord.status.in_(("needs_review", "ready_for_review")))).all()]
    print("open days:", len(open_ids))
    refused = 0
    for rid in open_ids:
        r = c.post(f"/leave/departments/review/{rid}/resolve",
                   data={"code": "PRESENT", "reason": "Acceptance walk: the department file marks the day present",
                         "clock_in": "2026-11-01T08:00:00", "clock_out": "2026-11-01T16:00:00",
                         "csrf_token": csrf(c.get("/leave/departments"))}, follow_redirects=False)
        if "resolved" not in r.headers.get("location", ""):
            refused += 1
            if refused <= 3:
                print("  refused", rid, r.headers.get("location"))
    print("resolved:", len(open_ids) - refused, "refused:", refused)

    ap = c.post(f"/attendance/months/{month_id}/approve",
                data={"reason": "Acceptance walk", "coverage_confirmed": "1", "csrf_token": csrf(c.get("/attendance/months"))},
                follow_redirects=False)
    print("month approve:", ap.status_code, ap.headers.get("location"), "" if ap.status_code == 303 else ap.text[:160])
    if ap.status_code != 303:
        sys.exit(1)
    run = c.post("/payroll", data={"year": "2026", "month": "11", "threeway_ack": "1",
                                   "csrf_token": csrf(c.get("/payroll"))}, follow_redirects=False)
    print("create run:", run.status_code, run.headers.get("location"))
    with SessionLocal() as db:
        pr = db.scalar(select(PayrollRun).where(PayrollRun.period_start == START))
        print("run:", None if pr is None else (pr.id, pr.status))
        if pr is None:
            sys.exit(1)
        run_id = pr.id
    for path, payload in ((f"/payroll/runs/{run_id}/approve", {"reason": "Acceptance walk"}),
                          (f"/payroll/runs/{run_id}/send-to-finance", {})):
        payload["csrf_token"] = csrf(c.get(f"/payroll/runs/{run_id}"))
        out = c.post(path, data=payload, follow_redirects=False)
        print(path.rsplit("/", 1)[-1], out.status_code, out.headers.get("location"))
    c.post("/logout", data={"csrf_token": "x"}, follow_redirects=False)
    login(c, "finance-admin")
    reg = c.post(f"/payroll/runs/{run_id}/register-approve",
                 data={"csrf_token": csrf(c.get(f"/payroll/runs/{run_id}"))}, follow_redirects=False)
    print("register approve:", reg.status_code, reg.headers.get("location"))
    with SessionLocal() as db:
        item = db.scalar(select(PayrollItem).where(PayrollItem.payroll_run_id == run_id))
        print("item:", None if item is None else (item.id, str(item.net_pay), str(item.base_salary)))
        if item is None:
            sys.exit(1)
        item_id, net = item.id, item.net_pay
    pdf = c.get(f"/payroll/runs/{run_id}/items/{item_id}/payslip.pdf")
    print("payslip:", pdf.status_code, pdf.headers.get("content-type"), len(pdf.content))
    if pdf.status_code == 200:
        with open("/downloads/payslip.pdf", "wb") as handle:
            handle.write(pdf.content)
        print("SAVED net_pay =", net)

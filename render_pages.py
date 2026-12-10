"""Render /schedules, /sync/status and /attendance/threeway-review in ar, en and zh with synthetic rows, for looking at.

An inspection tool, not a test: it seeds rows marked RENDER-*, writes one HTML file per language and page, and then
deletes what it seeded, because a row left in the test database makes an unrelated test count it and fail (Main,
10 Dec 2026). Screenshot with:
  google-chrome --headless=new --disable-gpu --no-sandbox --hide-scrollbars --window-size=1500,1400 \
      --screenshot=/downloads/en-schedules.png file:///tmp/pages/en/schedules.html
"""
import datetime as dt
import json
import os
import re
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app import main
from app.db import SessionLocal
from app.models import (AdminAccount, AttendanceDailyRecord, AuditLog, Department, Employee, ScheduleWeek,
                        SyncDeviceState, SyncRefusedPush)
from app.security import hash_password

OUT = Path("/tmp/pages")
PASSWORD = "Render-Only-Pass-123!"
USER = "render-admin"
PERIOD_START = dt.date(2026, 12, 1)
PERIOD_END = dt.date(2026, 12, 31)


def _no_audit(db, action, entity_id, needle):
    """True when no row of this action on this record already carries `needle` in its value (audit rows cannot be deleted)."""
    rows = db.scalars(select(AuditLog).where(AuditLog.action == action, AuditLog.entity_id == entity_id)).all()
    return not any(needle in (row.new_value or "") for row in rows)


def seed_account_and_employees():
    with SessionLocal() as db:
        if db.scalar(select(AdminAccount).where(AdminAccount.username == USER)) is None:
            db.add(AdminAccount(username=USER, password_hash=hash_password(PASSWORD), role="system_admin", active=True))
            db.commit()
        departments = {}
        for name in ("Housekeeping", "Reception"):
            dept = db.scalar(select(Department).where(Department.name == name))
            if dept is None:
                dept = Department(name=name, name_en=name, active=True)
                db.add(dept)
                db.commit()
            departments[name] = dept.id
        people = [
            ("RENDER-1", "Sara Youssef Mahmoud", departments["Housekeeping"], "Room attendant"),
            ("RENDER-2", "Mohamed Adel Hassan", departments["Reception"], "Receptionist"),
            # A name that only exists in Arabic: the EN and ZH pages must carry it as a name, not translate it.
            ("RENDER-3", "منى عبد الرحمن سيد", departments["Housekeeping"], "Room attendant"),
        ]
        for code, name, dept_id, position in people:
            if db.scalar(select(Employee).where(Employee.code == code)) is None:
                db.add(Employee(code=code, full_name=name, department_id=dept_id, position=position, status="active",
                                basic_salary=7000, daily_hours=8, hire_date=dt.date(2024, 3, 15)))
        db.commit()
        return departments


def seed_schedule_weeks(departments):
    """A month of weeks in three different states, so the table renders rows instead of 'no data'."""
    weeks = [dt.date(2026, 11, 28), dt.date(2026, 12, 5), dt.date(2026, 12, 12), dt.date(2026, 12, 19),
             dt.date(2026, 12, 26)]
    plan = {"Housekeeping": {0: "draft", 1: "returned", 2: "approved"},
            "Reception": {1: "draft", 2: "returned"}}
    with SessionLocal() as db:
        number = 9000
        for name, by_index in plan.items():
            for index, status in by_index.items():
                number += 1
                existing = db.scalar(select(ScheduleWeek).where(ScheduleWeek.department_id == departments[name],
                                                               ScheduleWeek.week_start == weeks[index]))
                if existing is None:
                    db.add(ScheduleWeek(department_id=departments[name], week_start=weeks[index], status=status,
                                        export_id=number, created_by=USER))
                else:
                    existing.status = status
                    existing.export_id = existing.export_id or number
        db.commit()


def seed_sync():
    """Two paired devices, one of them refused after a restore, plus a waiting row and a replaced value."""
    now = dt.datetime.now(dt.timezone.utc)
    with SessionLocal() as db:
        for device_id, role, status in (("TABLET-HOUSEKEEPING-01", "assistant_manager", "active"),
                                        ("DESK-FINANCE-02", "finance", "active")):
            row = db.get(SyncDeviceState, device_id)
            if row is None:
                db.add(SyncDeviceState(device_id=device_id, role=role, status=status, last_received_at=now))
            else:
                row.last_received_at = now
        if not db.scalar(select(SyncRefusedPush).where(SyncRefusedPush.device_id == "DESK-FINANCE-02")):
            db.add(SyncRefusedPush(device_id="DESK-FINANCE-02", role="finance", reason="device_epoch_newer",
                                   device_epoch="epoch-7", main_epoch="epoch-6", max_origin_counter=41, row_count=3,
                                   refused_at=now, status="open"))
        for entity, uid, field, reason in (
                ("employees", "6f1c2a90-1d3e-4b55-9a11-0e2c7d4a51aa", "basic_salary", "parent_not_found"),
                ("attendance_daily_records", "b74e0d21-77aa-4c3f-8f0e-2a1b9c6d3e55", "status", "record_deleted_on_main")):
            if _no_audit(db, "sync_pull_row_skipped", uid, field):
                db.add(AuditLog(actor="sync", action="sync_pull_row_skipped", entity_type=entity, entity_id=uid,
                                new_value=json.dumps({"field": field}), reason=reason, created_at=now))
        if _no_audit(db, "sync_pull_main_value_overwrote_device", "6f1c2a90-1d3e-4b55-9a11-0e2c7d4a51aa", "position"):
            db.add(AuditLog(actor="sync", action="sync_pull_main_value_overwrote_device", entity_type="employees",
                            entity_id="6f1c2a90-1d3e-4b55-9a11-0e2c7d4a51aa",
                            new_value=json.dumps({"field": "position", "device_old_value": "Receptionist",
                                                  "main_value": "Front office agent"}), created_at=now))
        db.commit()


def seed_threeway():
    """Two open days with real issue codes, listed by a run, so the review cards render their reasons and differences."""
    with SessionLocal() as db:
        sara = db.scalar(select(Employee).where(Employee.code == "RENDER-1"))
        mona = db.scalar(select(Employee).where(Employee.code == "RENDER-3"))
        plan = [
            (sara, dt.date(2026, 12, 3), [{"code": "schedule_shift_no_punches", "sources": ["schedule", "fingerprint"],
                                           "difference": {"schedule": "09:00-17:00", "fingerprint": "—"}}],
             ["schedule", "department"]),
            (mona, dt.date(2026, 12, 4), [
                {"code": "shift_start_outside_window", "sources": ["fingerprint", "schedule"],
                 "difference": {"fingerprint": "08:02", "schedule": "09:00"}},
                {"code": "department_leave_but_punched", "sources": ["fingerprint", "department"],
                 "difference": {"fingerprint": "08:02-17:10", "department": "A"}}],
             ["fingerprint", "schedule", "department"]),
        ]
        listed = 0
        for employee, work_date, issues, sources_present in plan:
            record = db.scalar(select(AttendanceDailyRecord).where(AttendanceDailyRecord.employee_id == employee.id,
                                                                  AttendanceDailyRecord.work_date == work_date))
            if record is None:
                record = AttendanceDailyRecord(employee_id=employee.id, work_date=work_date, status="ready_for_review",
                                               worked_minutes=480)
                db.add(record)
                db.commit()
            if _no_audit(db, "threeway_review_listed", str(record.id), '"verdict_hash":"seeded"'):
                db.add(AuditLog(actor=USER, action="threeway_review_listed", entity_type="attendance_daily_record",
                            entity_id=str(record.id), reason="مراجعة المصادر الثلاثة", new_value=json.dumps({
                                "source": "threeway_review", "period_start": PERIOD_START.isoformat(),
                                "period_end": PERIOD_END.isoformat(), "employee_id": employee.id,
                                "work_date": work_date.isoformat(), "issues": issues,
                                "sources_present": sources_present, "verdict_hash": "seeded"},
                                separators=(",", ":"))))
            listed += 1
        if _no_audit(db, "threeway_review_run", PERIOD_START.isoformat(), "listed"):
            db.add(AuditLog(actor=USER, action="threeway_review_run", entity_type="attendance_month",
                        entity_id=PERIOD_START.isoformat(), reason="مراجعة المصادر الثلاثة", new_value=json.dumps({
                            "verdicts": 26, "auto": 21, "approved": 21, "skipped": 3, "review": 2, "listed": listed,
                            "resolved_earlier": 0})))
        db.commit()



def punch_fixture_bytes():
    """A device attendance report shaped like the vendor export, carrying the RENDER employee codes.

    The route test's fixture uses employee ids 7 and 8, which belong to nobody here, so the page came back as an
    empty state and proved nothing about the card it draws.
    """
    import io
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Att.log report"
    ws.append(["Attendance Record"])
    ws.append([])
    ws.append(["Att. Time", "", "2026-07-01 ~ 2026-07-31"] + [""] * 6 + ["Tabulation", "", "2026-08-02"])
    ws.append([float(d) for d in range(1, 32)])
    # Suspicious cells, not tidy ones: a repeated punch and an impossible hour are what draw a review card.
    for code, name, cells in (("RENDER-1", "Sara Youssef Mahmoud", {1: "10:2816:31", 3: "08:0212:0612:0612:1"}),
                              ("RENDER-2", "Mohamed Adel Hassan", {0: "07:5716:03", 9: "99:99"})):
        ws.append(["ID:", "", code, "", "", "", "", "", "Name:", "", name])
        row = [""] * 31
        for index, value in cells.items():
            row[index] = value
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


seed_account_and_employees()
seed_schedule_weeks(seed_account_and_employees())
seed_sync()
seed_threeway()

from app.sync_status_routes import register_sync_routes

register_sync_routes(main.app, main.templates, enabled=True, role="main")

main.send_login_alert = lambda *a, **k: None
main.send_telegram_login_event = lambda *a, **k: None

PAGES = {"/schedules?month=2026-12": "schedules", "/sync/status": "sync_status",
         "/attendance/threeway-review?year=2026&month=12": "threeway_review",
         "/security-roster": "security_roster", "/leave/departments": "leave_departments",
         "/leave/tier-recalc": "leave_tier_recalc"}


def token(html):
    found = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return found.group(1) if found else ""


def cleanup():
    """Delete every row this tool seeds, dependants first, each group in its own transaction.

    The admin account stays: audit rows are immutable and reference it, so deleting it fails and takes the whole
    transaction with it. One account that no test counts is cheaper than an aborted cleanup.
    """
    import datetime as _dt
    from sqlalchemy import delete as _delete
    from app.models import (AdvanceRequest, AttendanceDailyRecord, AttendanceImportBatch, AttendanceImportIssue,
                            AttendancePunch, PayrollItem, PayrollPayment, PayrollRun, ScheduleWeek,
                            SecurityShiftAssignment, SyncDeviceState, SyncRefusedPush)
    with SessionLocal() as db:
        ids = list(db.scalars(select(Employee.id).where(Employee.code.like("RENDER-%"))))
        runs = list(db.scalars(select(PayrollRun.id).where(PayrollRun.created_by == "render-card")))
        items = list(db.scalars(select(PayrollItem.id).where(PayrollItem.payroll_run_id.in_(runs or {-1}))))
        batches = list(db.scalars(select(AttendanceImportBatch.id).where(
            AttendanceImportBatch.uploaded_by == USER)))
    statements = (
        _delete(PayrollPayment).where(PayrollPayment.payroll_item_id.in_(items or {-1})),
        _delete(PayrollItem).where(PayrollItem.id.in_(items or {-1})),
        _delete(PayrollRun).where(PayrollRun.id.in_(runs or {-1})),
        _delete(AttendancePunch).where(AttendancePunch.import_batch_id.in_(batches or {-1})),
        _delete(AttendanceImportIssue).where(AttendanceImportIssue.import_batch_id.in_(batches or {-1})),
        _delete(AttendanceImportBatch).where(AttendanceImportBatch.id.in_(batches or {-1})),
        _delete(AdvanceRequest).where(AdvanceRequest.employee_id.in_(ids or {-1})),
        _delete(SecurityShiftAssignment).where(SecurityShiftAssignment.employee_id.in_(ids or {-1})),
        _delete(AttendanceDailyRecord).where(AttendanceDailyRecord.employee_id.in_(ids or {-1})),
        _delete(Employee).where(Employee.id.in_(ids or {-1})),
        _delete(ScheduleWeek).where(ScheduleWeek.week_start >= _dt.date(2026, 12, 1)),
        _delete(SyncRefusedPush).where(SyncRefusedPush.device_id.like("DESK-%")),
        _delete(SyncDeviceState).where(SyncDeviceState.device_id.like("RENDER-%")),
    )
    for statement in statements:
        with SessionLocal.begin() as db:
            db.execute(statement)
    print("seeds deleted")


with TestClient(main.app) as client:
    login_page = client.get("/login")
    response = client.post("/login", data=dict(csrf_token=token(login_page.text), username=USER, password=PASSWORD),
                           follow_redirects=False)
    print("login:", response.status_code)
    for language in ("ar", "en", "zh"):
        client.get(f"/language/{language}")
        for path, name in PAGES.items():
            page = client.get(path)
            body = page.text
            body = body.replace('href="/static/', 'href="file:///downloads/w/fix/app/static/')
            body = body.replace('src="/static/', 'src="file:///downloads/w/fix/app/static/')
            target = OUT / language / f"{name}.html"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8")
            print(f"{language} {path}: {page.status_code} -> {target} ({len(body)} bytes)")
        # The punch review only draws its cards after a real upload, so post a device report for the RENDER employees.
        page = client.get("/attendance/punch-review")
        posted = client.post("/attendance/punch-review", data={"csrf_token": token(page.text)},
                             files={"file": ("att.xlsx", punch_fixture_bytes())})
        body = posted.text
        body = body.replace('href="/static/', 'href="file:///downloads/w/fix/app/static/')
        body = body.replace('src="/static/', 'src="file:///downloads/w/fix/app/static/')
        target = OUT / language / "attendance_punch_review.html"
        target.write_text(body, encoding="utf-8")
        print(f"{language} /attendance/punch-review (upload): {posted.status_code} -> {target} ({len(body)} bytes)")

cleanup()

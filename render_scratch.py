"""Render real routes against a throwaway database, for looking at the pixels (Main, 10 Dec 2026).

Every render runs the actual route on a scratch database that is created, migrated, seeded, rendered and dropped
in one run, so nothing is left behind in `test_ins_fresh`. Approval screens write audit rows that cannot be
deleted, and that is exactly why they are rendered here and not in the shared test database.

    /tmp/v311/bin/python render_scratch.py                 # every page in PAGES
    /tmp/v311/bin/python render_scratch.py roster leave    # just these

The HTML lands in /tmp/pages/<language>/<name>.html with absolute static paths, so a headless screenshot works:
    google-chrome --headless --no-sandbox --disable-gpu --hide-scrollbars --window-size=1400,1500 \
        --screenshot=/downloads/ar-roster.png file:///tmp/pages/ar/roster.html
"""
import datetime as dt
import io
import os
import re
import subprocess
import sys
from pathlib import Path

DB = "render_scratch"
URL = f"postgresql+psycopg://postgres@127.0.0.1:55432/{DB}"
ADMIN_URL = "postgresql://postgres@127.0.0.1:55432/postgres"
REPO = Path("/downloads/w/fix")
OUT = Path("/tmp/pages")
PASSWORD = "Render-Only-Pass-123!"
USER = "render-admin"
WEEK_START = dt.date(2026, 12, 5)          # a Saturday: the table refuses any other weekday


def recreate_database():
    import psycopg
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {DB}")


def migrate():
    env = {**os.environ, "DATABASE_URL": URL}
    done = subprocess.run(["/tmp/v311/bin/alembic", "upgrade", "head"], cwd=REPO, env=env,
                          capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"alembic upgrade failed:\n{done.stderr[-2000:]}")


def drop_database():
    import psycopg
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")


recreate_database()
migrate()
os.environ["DATABASE_URL"] = URL
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SESSION_SECRET", "x0123456789abcdef0123456789abcdef")
sys.path.insert(0, str(REPO))

from fastapi.testclient import TestClient          # noqa: E402
from sqlalchemy import select                      # noqa: E402

from app import main                               # noqa: E402
from app.db import SessionLocal                    # noqa: E402
from app.models import (AdminAccount, AttendanceDailyRecord, AuditLog, Department,  # noqa: E402
                        DepartmentWorkbookExport, DepartmentWorkbookPreparation, Employee, ScheduleWeek,
                        SecurityShiftAssignment, ShiftPattern, SyncDeviceState)
from app.security import hash_password             # noqa: E402


def token(html):
    found = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return found.group(1) if found else ""


def seed_base():
    """One admin, two departments, three employees: the smallest base every screen needs."""
    import json
    with SessionLocal.begin() as db:
        db.add(AdminAccount(username=USER, password_hash=hash_password(PASSWORD), role="system_admin", active=True,
                            display_name="مدير الرندر"))
        departments = {}
        for name, name_en in (("Housekeeping", "Housekeeping"), ("Reception", "Reception")):
            department = Department(name=name, name_en=name_en, active=True)
            db.add(department)
            db.flush()
            departments[name] = department.id
        people = [("RENDER-1", "Sara Youssef Mahmoud", "Housekeeping", "Room attendant", "7"),
                  ("RENDER-2", "Mohamed Adel Hassan", "Reception", "Receptionist", "8"),
                  ("RENDER-3", "منى عبد الرحمن سيد", "Housekeeping", "Room attendant", None)]
        for code, name, department, position, fingerprint in people:
            db.add(Employee(code=code, full_name=name, department_id=departments[department], position=position,
                            status="active", basic_salary=7000, daily_hours=8, hire_date=dt.date(2024, 3, 15),
                            fingerprint_id=fingerprint))
        db.flush()
        for index, status in ((0, "draft"), (1, "returned"), (2, "approved")):
            db.add(ScheduleWeek(department_id=departments["Housekeeping"],
                                week_start=WEEK_START + dt.timedelta(days=7 * index), status=status,
                                export_id=9100 + index, created_by=USER))
        db.add(SyncDeviceState(device_id="RENDER-TABLET-01", role="assistant_manager", status="active",
                               last_received_at=dt.datetime.now(dt.timezone.utc)))
        return departments


def seed_threeway():
    import json
    with SessionLocal() as db:
        sara = db.scalar(select(Employee).where(Employee.code == "RENDER-1"))
        mona = db.scalar(select(Employee).where(Employee.code == "RENDER-3"))
        for employee, work_date, issues, sources in (
                (sara, dt.date(2026, 12, 3), [{"code": "schedule_shift_no_punches", "sources": ["schedule", "fingerprint"],
                                               "difference": {"schedule": "09:00-17:00", "fingerprint": "—"}}],
                 ["schedule", "department"]),
                (mona, dt.date(2026, 12, 4), [{"code": "shift_start_outside_window", "sources": ["fingerprint", "schedule"],
                                               "difference": {"fingerprint": "08:02", "schedule": "09:00"}}],
                 ["fingerprint", "schedule"])):
            record = AttendanceDailyRecord(employee_id=employee.id, work_date=work_date, status="ready_for_review",
                                           worked_minutes=480)
            db.add(record)
            db.flush()
            db.add(AuditLog(actor=USER, action="threeway_review_listed", entity_type="attendance_daily_record",
                            entity_id=str(record.id), reason="مراجعة المصادر الثلاثة", new_value=json.dumps({
                                "source": "threeway_review", "period_start": "2026-12-01", "period_end": "2026-12-31",
                                "employee_id": employee.id, "work_date": work_date.isoformat(), "issues": issues,
                                "sources_present": sources, "verdict_hash": "seeded"}, separators=(",", ":"))))
        db.commit()


def seed_roster():
    """Two guards on approved shifts: the approval row is an audit row, which is why this page lives in the scratch."""
    import json
    with SessionLocal() as db:
        department = db.scalar(select(Department).where(Department.name == "Reception"))
        pattern = ShiftPattern(department_id=department.id, code="RENDER-DAY", name="Morning", start_time=dt.time(8, 0),
                               end_time=dt.time(16, 0), match_before_minutes=30, match_after_minutes=30, active=True)
        db.add(pattern)
        db.flush()
        for index, code in enumerate(("RENDER-1", "RENDER-2")):
            employee = db.scalar(select(Employee).where(Employee.code == code))
            day = WEEK_START + dt.timedelta(days=1 + index)
            db.add(SecurityShiftAssignment(employee_id=employee.id, work_date=day, shift_pattern_id=pattern.id))
        db.commit()


def punch_fixture_bytes(bad_row=None):
    """A device report for the seeded employees, carrying a repeated punch and an impossible hour."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Att.log report"
    ws.append(["Attendance Record"])
    ws.append([])
    ws.append(["Att. Time", "", "2026-07-01 ~ 2026-07-31"] + [""] * 6 + ["Tabulation", "", "2026-08-02"])
    ws.append([float(d) for d in range(1, 32)])
    rows = [("RENDER-1", "Sara Youssef Mahmoud", {1: "10:2816:31", 3: "08:0212:0612:0612:1"}),
            ("RENDER-2", "Mohamed Adel Hassan", {0: "07:5716:03", 9: "99:99"})]
    if bad_row:
        # An unknown code and an impossible hour, so the import screen has real issues to list. The suffix keeps each
        # language's upload a different file: the importer refuses the same bytes twice as "already imported".
        rows.append((f"RENDER-{bad_row.upper()}99", "Nobody On The Roster", {2: "99:99"}))
    for code, name, cells in rows:
        ws.append(["ID:", "", code, "", "", "", "", "", "Name:", "", name])
        row = [""] * 31
        for index, value in cells.items():
            row[index] = value
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def page_punch(client, language):
    """The punch review draws its cards only after an upload, so post a real device report first."""
    opening = client.get("/attendance/punch-review")
    return client.post("/attendance/punch-review", data={"csrf_token": token(opening.text)},
                       files={"file": ("att.xlsx", punch_fixture_bytes())})


def page_import(client, language):
    """The import screen lists issues only after a file is stored, so upload one with a row nobody matches."""
    opening = client.get("/attendance/import")
    # A distinct filename per language: the same file twice is refused as a duplicate import.
    return client.post("/attendance/import", data={"csrf_token": token(opening.text), "source_type": "fingerprint"},
                       files={"file": (f"att-{language}.xlsx", punch_fixture_bytes(bad_row=language))})


def seed_departments_receipt():
    """A saved department-file review receipt: the line that printed a raw ISO timestamp.

    The route formats `created_at` with isoformat(timespec='seconds'), so the receipt history is exactly
    where a raw timestamp used to reach the screen.
    """
    import json
    with SessionLocal() as db:
        export = DepartmentWorkbookExport(id="RENDER-EXPORT-0001", actor_id=1,
                                          manifest_json=json.dumps({"seeded": True}), manifest_sha256="0" * 64,
                                          source_digest="1" * 64,
                                          created_at=dt.datetime(2026, 12, 10, 3, 2, 28, tzinfo=dt.timezone.utc))
        db.add(export)
        db.flush()
        db.add(DepartmentWorkbookPreparation(export_id=export.id, return_sha256="2" * 64, actor_id=1,
                                             evidence_json=json.dumps({"seeded": True}),
                                             created_at=dt.datetime(2026, 12, 10, 3, 2, 28, tzinfo=dt.timezone.utc)))
        db.commit()


PAGES = {
    "schedules": ("/schedules?month=2026-12", None),
    "threeway": ("/attendance/threeway-review?year=2026&month=12", None),
    "roster": ("/security-roster", None),
    "punch": ("/attendance/punch-review", page_punch),
    "import": ("/attendance/import", page_import),
    "departments": ("/leave/departments", None),
    "tier": ("/leave/tier-recalc", None),
    "dashboard": ("/", None),
    "insurance": ("/leave/insurance-years", None),
    "audit": ("/settings/audit", None),
}


def main_run(names):
    seed_base()
    seed_threeway()
    seed_roster()
    seed_departments_receipt()
    with TestClient(main.app) as client:
        login = client.get("/login")
        client.post("/login", data=dict(csrf_token=token(login.text), username=USER, password=PASSWORD),
                    follow_redirects=False)
        for language in ("ar", "en", "zh"):
            client.get(f"/language/{language}")
            for name in names:
                path, action = PAGES[name]
                response = action(client, language) if action else client.get(path)
                body = response.text.replace('href="/static/', 'href="file:///downloads/w/fix/app/static/')
                body = body.replace('src="/static/', 'src="file:///downloads/w/fix/app/static/')
                target = OUT / language / f"{name}.html"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body, encoding="utf-8")
                pairs = re.findall(r'kv-label">([^<]*)</span><span class="kv-value">(.{0,40})', body)
                print(f"{language} {path}: {response.status_code} -> {target} ({len(body)} bytes) pairs={len(pairs)}")


if __name__ == "__main__":
    names = sys.argv[1:] or list(PAGES)
    try:
        main_run(names)
    finally:
        drop_database()
        print("scratch database dropped")

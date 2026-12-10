"""HTTP guards and flows of the weekly schedule screens (U4): HR only, CSRF, export, return with stubbed seams.

Runs on the configured PostgreSQL database rather than sqlite: the schedule week table's Saturday CHECK is PostgreSQL-only, so
the suite's sqlite fixtures cannot build this schema. Every row this file writes is created here and removed afterwards.
"""
import re
import uuid
from datetime import date

import pytest
from sqlalchemy import delete, select

from app import i18n, schedule_routes
from app.attendance_reasons import reason_text
from app.main import app as main_app

# app.schedule_routes is in app.threeway_plugins.PLUGIN_MODULES, so importing app.main mounts it on the app above.

PASSWORD = "Synthetic-Schedule-1500!"
ARABIC = re.compile(r"[\u0600-\u06FF]")
SATURDAY = "2026-12-05"      # Saturday, inside December 2026
TUESDAY = "2026-12-01"       # the same month, not a week start
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match, "the page carries a csrf token"
    return match.group(1)


@pytest.fixture()
def schedule_client(monkeypatch):
    from fastapi.testclient import TestClient

    from app.db import SessionLocal
    from app.models import AdminAccount, AdminSession, Department, ScheduleWeek
    from app.security import hash_password

    tag = uuid.uuid4().hex[:8]
    created_departments = []
    with SessionLocal() as db:
        account = AdminAccount(username="sch-" + tag, password_hash=hash_password(PASSWORD), active=True,
                               role="system_admin")
        db.add(account)
        db.flush()
        account_id, username = account.id, account.username
        department_ids = {}
        for name in ("Housekeeping", "Reception"):
            department = db.scalar(select(Department).where(Department.name == name))
            if department is None:
                department = Department(name=name, name_en=name, active=True)
                db.add(department)
                db.flush()
                created_departments.append(department.id)
            department_ids[name] = department.id
        other = Department(name="Other " + tag, name_en="Other", active=True)
        db.add(other)
        db.flush()
        other_id = other.id
        created_departments.append(other_id)
        # A week register row left by an earlier run would be updated instead of created; start from a clean register.
        db.execute(delete(ScheduleWeek).where(
            ScheduleWeek.department_id.in_(list(department_ids.values())),
            ScheduleWeek.week_start == date(2026, 12, 5)))
        db.commit()

    monkeypatch.setattr(main_app, "send_login_alert", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(main_app, "send_telegram_login_event", lambda *a, **k: None, raising=False)

    with TestClient(main_app) as client:
        client.schedule_username = username
        client.schedule_account_id = account_id
        client.schedule_departments = department_ids
        client.schedule_other_department = other_id
        client.schedule_extra_accounts = []
        yield client

    with SessionLocal() as db:
        db.execute(delete(ScheduleWeek).where(
            ScheduleWeek.department_id.in_(list(client.schedule_departments.values())),
            ScheduleWeek.week_start == date(2026, 12, 5)))
        # Accounts are never deleted in this product (a database rule refuses the last administrator), so the test accounts
        # created here are deactivated and their sessions removed instead.
        for name in client.schedule_extra_accounts:
            row = db.scalar(select(AdminAccount).where(AdminAccount.username == name))
            if row is not None:
                db.execute(delete(AdminSession).where(AdminSession.admin_account_id == row.id))
                row.active = False
        db.execute(delete(AdminSession).where(AdminSession.admin_account_id == account_id))
        account = db.get(AdminAccount, account_id)
        if account is not None:
            account.active = False
        db.execute(delete(Department).where(Department.id.in_(created_departments)))
        db.commit()


def login(client, username=None, password=PASSWORD):
    page = client.get("/login")
    response = client.post("/login", data={"username": username or client.schedule_username, "password": password,
                                           "csrf_token": csrf(page)}, follow_redirects=False)
    assert response.status_code == 303, response.text


def add_account(client, username, role):
    from app.db import SessionLocal
    from app.models import AdminAccount
    from app.security import hash_password

    with SessionLocal() as db:
        db.add(AdminAccount(username=username, password_hash=hash_password(PASSWORD), active=True, role=role))
        db.commit()
    client.schedule_extra_accounts.append(username)
    return username


def week_rows(client):
    from app.db import SessionLocal
    from app.models import ScheduleWeek

    with SessionLocal() as db:
        return db.scalars(select(ScheduleWeek).where(
            ScheduleWeek.department_id.in_(list(client.schedule_departments.values())),
            ScheduleWeek.week_start == date(2026, 12, 5))).all()


def upload(client, payload=b"PK-synthetic-return", language=None):
    if language:
        client.cookies.set("my_hr_language", language)
    token = csrf(client.get("/schedules"))
    return client.post("/schedules/return", data={"csrf_token": token},
                       files={"workbook": ("week.xlsx", payload, XLSX)}, follow_redirects=False)


class Parsed:
    """What U3's parse returns: the issues it found, in the neutral columns the screen prints."""

    def __init__(self, issues=(), week_start=None):
        self.issues = list(issues)
        self.week_start = week_start


def test_hr_opens_the_screen_with_both_weekly_departments(schedule_client):
    client = schedule_client
    login(client)
    page = client.get("/schedules")
    assert page.status_code == 200
    assert "Housekeeping" in page.text and "Reception" in page.text
    assert "Other " not in page.text
    # December 2026 starts on a Tuesday, so its first week starts on Saturday 28 November.
    for shown in ("28/11/2026", "05/12/2026", "26/12/2026"):
        assert shown in page.text, shown
    assert "لم يُصدَّر بعد" in page.text


def test_finance_opens_the_screen_like_hr(schedule_client):
    """Mo, 3 Dec 2026: finance has the same write powers as HR (except accounts, passwords, backup)."""
    client = schedule_client
    username = add_account(client, "sch-fin-%s" % uuid.uuid4().hex[:6], "finance")
    login(client, username)
    assert client.get("/schedules", follow_redirects=False).status_code == 200


def test_the_assistant_opens_the_screen_and_exports(schedule_client, monkeypatch):
    """Mo, 4 Dec 2026 18:10/18:20 (through Main, 5 Dec): the assistant enters the returned schedule."""
    client = schedule_client
    username = add_account(client, "sch-ass-%s" % uuid.uuid4().hex[:6], "assistant_manager")
    login(client, username)
    monkeypatch.setattr(schedule_routes, "_build_week_workbook", lambda db, **kw: b"PK-synthetic-week")
    token = csrf(client.get("/schedules"))
    exported = client.post("/schedules/export",
                           data={"department_id": str(client.schedule_departments["Housekeeping"]),
                                 "week_start": SATURDAY, "csrf_token": token}, follow_redirects=False)
    assert exported.status_code == 200 and exported.content.startswith(b"PK")
    # The bundle is its own: the assistant gets nothing else that require_staff_write guards.
    assert client.get("/settings/accounts", follow_redirects=False).status_code in (302, 303, 403)


def test_anonymous_cannot_open_or_post(schedule_client):
    client = schedule_client
    assert client.get("/schedules", follow_redirects=False).status_code in (303, 401)
    response = client.post("/schedules/export", data={"department_id": "1", "week_start": SATURDAY},
                           follow_redirects=False)
    assert response.status_code in (303, 401, 403)


def test_export_needs_the_csrf_token(schedule_client):
    client = schedule_client
    login(client)
    response = client.post("/schedules/export",
                           data={"department_id": str(client.schedule_departments["Housekeeping"]),
                                 "week_start": SATURDAY}, follow_redirects=False)
    assert response.status_code == 403


def test_export_downloads_the_empty_week_and_records_its_number(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    calls = []

    def builder(db, *, department_id, week_start, export_id):
        calls.append((department_id, week_start, export_id))
        return b"PK-synthetic-week"

    monkeypatch.setattr(schedule_routes, "_build_week_workbook", builder)
    token = csrf(client.get("/schedules"))
    response = client.post("/schedules/export",
                           data={"department_id": str(client.schedule_departments["Reception"]),
                                 "week_start": SATURDAY, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == XLSX
    assert 'filename="schedule-Reception-2026-12-05.xlsx"' in response.headers["content-disposition"]
    assert response.content == b"PK-synthetic-week"
    assert len(calls) == 1
    department_id, week_start, export_id = calls[0]
    assert (department_id, week_start) == (client.schedule_departments["Reception"], date(2026, 12, 5))
    assert isinstance(export_id, int) and export_id > 0
    rows = week_rows(client)
    assert len(rows) == 1
    assert (rows[0].week_start, rows[0].status, rows[0].export_id) == (date(2026, 12, 5), "draft", export_id)
    # The screen now shows the week as exported.
    client.cookies.set("my_hr_language", "ar")
    assert "مُصدَّر" in client.get("/schedules?month=2026-12").text


def test_the_export_number_is_on_the_week_row_before_the_file_is_built(schedule_client, monkeypatch):
    """Main's rule: export_id is saved on schedule_weeks before the file leaves. The builder is handed a session in which
    the week row already carries that number, and the response is sent only after the commit."""
    client = schedule_client
    login(client)
    from app.db import SessionLocal
    from app.models import ScheduleWeek

    seen = {}

    def builder(db, *, department_id, week_start, export_id):
        row = db.scalar(select(ScheduleWeek).where(ScheduleWeek.department_id == department_id,
                                                   ScheduleWeek.week_start == week_start))
        seen["row"] = None if row is None else (row.export_id, row.status)
        seen["export_id"] = export_id
        return b"PK-synthetic-week"

    monkeypatch.setattr(schedule_routes, "_build_week_workbook", builder)
    token = csrf(client.get("/schedules"))
    response = client.post("/schedules/export",
                           data={"department_id": str(client.schedule_departments["Housekeeping"]),
                                 "week_start": SATURDAY, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 200, response.text
    assert seen["row"] == (seen["export_id"], "draft"), "the week row carries the export number before the file is built"
    with SessionLocal() as db:
        stored = db.scalar(select(ScheduleWeek.export_id).where(
            ScheduleWeek.department_id == client.schedule_departments["Housekeeping"],
            ScheduleWeek.week_start == date(2026, 12, 5)))
    assert stored == seen["export_id"], "the number the file carries is the number the database committed"

def test_a_second_export_takes_a_new_number(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    numbers = []
    monkeypatch.setattr(schedule_routes, "_build_week_workbook",
                        lambda db, *, department_id, week_start, export_id: numbers.append(export_id) or b"PK")
    token = csrf(client.get("/schedules"))
    for _ in range(2):
        assert client.post("/schedules/export",
                           data={"department_id": str(client.schedule_departments["Housekeeping"]),
                                 "week_start": SATURDAY, "csrf_token": token},
                           follow_redirects=False).status_code == 200
    assert len(numbers) == 2 and numbers[1] > numbers[0]
    assert week_rows(client)[0].export_id == numbers[1]


def test_export_refuses_a_week_that_does_not_start_on_saturday(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    calls = []
    monkeypatch.setattr(schedule_routes, "_build_week_workbook",
                        lambda db, *, department_id, week_start, export_id: calls.append(week_start) or b"PK")
    token = csrf(client.get("/schedules"))
    response = client.post("/schedules/export",
                           data={"department_id": str(client.schedule_departments["Housekeeping"]),
                                 "week_start": TUESDAY, "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/schedules?error=export")
    assert calls == []
    assert week_rows(client) == []


def test_export_refuses_a_department_without_a_weekly_schedule(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    calls = []
    monkeypatch.setattr(schedule_routes, "_build_week_workbook",
                        lambda db, *, department_id, week_start, export_id: calls.append(department_id) or b"PK")
    token = csrf(client.get("/schedules"))
    response = client.post("/schedules/export",
                           data={"department_id": str(client.schedule_other_department), "week_start": SATURDAY,
                                 "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/schedules?error=export")
    assert calls == []
    assert week_rows(client) == []


def test_return_shows_the_issues_and_stores_nothing(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    stored = []
    monkeypatch.setattr(schedule_routes, "_parse_returned_week", lambda db, payload: Parsed([
        {"row": 7, "date": date(2026, 12, 7), "employee_code": "MY-100", "cell": "D9", "code": "invalid_time"},
        {"row": 9, "date": "2026-12-08", "employee_code": None, "cell": "E9", "code": "unknown_employee_code"},
    ], week_start=date(2026, 12, 5)))
    monkeypatch.setattr(schedule_routes, "_store_returned_week",
                        lambda db, parsed, *, actor: stored.append(actor))
    response = upload(client)
    assert response.status_code == 200, response.text
    for shown in ("07/12/2026", "08/12/2026", "MY-100", "D9", "E9", "invalid_time", "unknown_employee_code",
                  "05/12/2026", "11/12/2026"):
        from app.attendance_reasons import reason_text
        assert reason_text(shown, "ar") in response.text, shown
        if "_" in shown:  # a code, not a date or an employee code the row must show
            assert shown not in response.text, "the raw code never reaches the page"
    assert stored == []


def test_return_stores_a_clean_week(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    parsed = Parsed(week_start=date(2026, 12, 5))
    stored = []

    def parser(db, payload):
        assert payload == b"PK-synthetic-return"
        return parsed

    monkeypatch.setattr(schedule_routes, "_parse_returned_week", parser)
    monkeypatch.setattr(schedule_routes, "_store_returned_week",
                        lambda db, value, *, actor: stored.append((value, actor)))
    response = upload(client)
    assert response.status_code == 303
    assert response.headers["location"] == "/schedules?stored=1&month=2026-12"
    assert stored == [(parsed, client.schedule_username)]


def test_return_refuses_an_empty_file(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    calls = []
    monkeypatch.setattr(schedule_routes, "_parse_returned_week",
                        lambda db, payload: calls.append(payload) or Parsed())
    response = upload(client, payload=b"")
    assert response.status_code == 200
    assert reason_text("empty_file", "ar") in response.text
    assert calls == []


def test_a_refused_file_is_shown_and_not_stored(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    stored = []

    def parser(db, payload):
        raise ValueError("wrong_week")

    monkeypatch.setattr(schedule_routes, "_parse_returned_week", parser)
    monkeypatch.setattr(schedule_routes, "_store_returned_week",
                        lambda db, parsed, *, actor: stored.append(actor))
    response = upload(client)
    assert response.status_code == 200
    from app.attendance_reasons import reason_text
    assert reason_text("wrong_week", "ar") in response.text
    assert "wrong_week" not in response.text, "the raw code never reaches the page"
    assert stored == []


def test_a_store_refusal_is_shown_and_not_committed(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    monkeypatch.setattr(schedule_routes, "_parse_returned_week", lambda db, payload: Parsed())

    def store(db, parsed, *, actor):
        raise ValueError("week_already_approved")

    monkeypatch.setattr(schedule_routes, "_store_returned_week", store)
    response = upload(client)
    assert response.status_code == 200
    from app.schedule_routes import UNKNOWN_ISSUE
    assert UNKNOWN_ISSUE["ar"] in response.text, "a code with no sentence shows what to do, not the code"
    assert "week_already_approved" not in response.text


def test_the_register_status_shows_in_the_page_language(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    monkeypatch.setattr(schedule_routes, "_build_week_workbook",
                        lambda db, *, department_id, week_start, export_id: b"PK")
    token = csrf(client.get("/schedules"))
    client.post("/schedules/export", data={"department_id": str(client.schedule_departments["Housekeeping"]),
                                           "week_start": SATURDAY, "csrf_token": token}, follow_redirects=False)
    client.cookies.set("my_hr_language", "en")
    page = client.get("/schedules?month=2026-12")
    assert "Exported" in page.text
    assert "Not exported yet" in page.text
    client.cookies.set("my_hr_language", "zh")
    assert "已导出" in client.get("/schedules?month=2026-12").text


def test_the_month_is_read_as_a_month_not_as_a_machine_code(schedule_client, monkeypatch):
    """the Security tile printed the raw "2026-12" next to the export button. The owner reads a month
    name in his own language and word order; the machine value stays in the form field and nowhere else."""
    client = schedule_client
    login(client)
    expected = {"ar": "ديسمبر 2026", "en": "December 2026", "zh": "2026年12月"}
    for language, label in expected.items():
        client.cookies.set("my_hr_language", language)
        page = client.get("/schedules?month=2026-12")
        assert page.status_code == 200, language
        assert label in page.text, (language, label)
        # The visible text never carries the machine code; the input's value attribute still does.
        assert ">2026-12<" not in page.text, language


def test_every_page_is_pure_in_its_own_language(schedule_client, monkeypatch):
    client = schedule_client
    login(client)
    monkeypatch.setattr(schedule_routes, "_parse_returned_week", lambda db, payload: Parsed([
        {"row": 3, "date": date(2026, 12, 7), "employee_code": "MY-100", "cell": "C3", "code": "invalid_time"},
    ], week_start=date(2026, 12, 5)))
    monkeypatch.setattr(schedule_routes, "_store_returned_week", lambda db, parsed, *, actor: None)
    pages = {}
    for language in ("ar", "en", "zh"):
        client.cookies.set("my_hr_language", language)
        pages[language] = client.get("/schedules")
        pages[language + "-issues"] = upload(client, language=language)
    for name, page in pages.items():
        assert page.status_code == 200, name
        if name.startswith("ar"):
            assert ARABIC.search(page.text), name
        else:
            assert not ARABIC.search(page.text), (name, ARABIC.search(page.text).group(0))


def test_the_wording_is_merged_into_the_app_catalog():
    """The plugin seam carries this unit's sentences, so the integrator adds one module name and nothing else."""
    assert i18n.EN["جدول الورديات"] == "Shift schedule"
    assert i18n.ZH["جدول الورديات"] == "排班表"
    assert i18n.EN["لم يُصدَّر بعد"] == "Not exported yet"
    assert i18n.ZH["لم يُصدَّر بعد"] == "尚未导出"


def test_a_weekly_department_is_matched_by_either_name():
    """SCH-5 (9 Dec 2026): the screen matched Department.name literally while the workbook matched name or name_en
    case-insensitively, so a department carrying an Arabic name and the English name Housekeeping exported from one path
    and was missing from the other."""
    from app.db import SessionLocal
    from app.models import Department
    from app.schedule_workbook import _department

    tag = uuid.uuid4().hex[:8]
    with SessionLocal() as db:
        department = Department(name="التدبير المنزلي " + tag, name_en="HOUSEKEEPING", active=True)
        db.add(department)
        db.flush()
        listed = [item.id for item in schedule_routes._weekly_departments(db)]
        assert department.id in listed, "the screen lists what the export path accepts"
        assert schedule_routes._weekly_department(db, department.id).id == department.id
        assert _department(db, department.id).id == department.id, "the workbook accepts the same row"
        other = Department(name="Other " + tag, name_en="Other", active=True)
        db.add(other)
        db.flush()
        assert other.id not in [item.id for item in schedule_routes._weekly_departments(db)]
        with pytest.raises(ValueError):
            _department(db, other.id)
        db.rollback()


def test_a_file_that_is_not_a_workbook_gets_the_unreadable_sentence_not_a_server_error(schedule_client):
    """a PDF or an empty "PK" came back as a 500 because BadZipFile is not a ValueError."""
    client = schedule_client
    login(client)
    from app.attendance_reasons import reason_text
    for payload in (b"%PDF-1.7 this is not a workbook", b"PK"):
        response = upload(client, payload)
        assert response.status_code == 200, response.text
        assert reason_text("unreadable_workbook", "ar") in response.text


def test_a_real_parse_issue_shows_its_row_date_and_employee(schedule_client, monkeypatch):
    """Review, 10 Dec 2026: the screen read its own column names off the parse's ReturnIssue, so every real issue
    printed a dash in the row, date and employee columns while the dict-shaped test above passed. The row comes from
    the cell the parser names, the date from work_date, and the employee from the code the id belongs to."""
    from app.db import SessionLocal
    from app.models import Employee
    from app.schedule_return import ReturnIssue
    client = schedule_client
    login(client)
    from decimal import Decimal
    department_id = next(iter(client.schedule_departments.values()))
    with SessionLocal() as db, db.begin():
        employee = Employee(code=f"MY-{uuid.uuid4().hex[:6]}", full_name="حارس",
                            department_id=department_id, position="Security", hire_date=date(2020, 1, 1),
                            basic_salary=Decimal(6000), daily_hours=Decimal(8))
        db.add(employee)
        db.flush()
        employee_id, employee_code = employee.id, employee.code
    monkeypatch.setattr(schedule_routes, "_parse_returned_week", lambda db, payload: Parsed([
        ReturnIssue("invalid_time", employee_id, date(2026, 12, 7), "الجدول", "D9", "raw")],
        week_start=date(2026, 12, 5)))
    try:
        response = upload(client)
        assert response.status_code == 200, response.text
        assert "07/12/2026" in response.text, "the date the parser names, not a dash"
        assert employee_code in response.text, "the employee code, not a dash"
        assert ">9<" in response.text, "the sheet row the cell points at"
    finally:
        # The employee goes before the fixture's teardown drops the department: left behind, the foreign key fails the
        # teardown and every later test in the file runs against a database holding a synthetic employee (Windows
        # shard 2/3, 10 Dec 2026).
        with SessionLocal() as cleanup, cleanup.begin():
            leftover = cleanup.get(Employee, employee_id)
            if leftover is not None:
                cleanup.delete(leftover)

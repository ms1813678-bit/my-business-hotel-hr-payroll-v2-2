"""Third-review batch: pure-function and import-level checks (fail before, pass after)."""
from datetime import date, datetime, time
import pytest
from app.attendance_import import parse_attendance_workbook
from app.attendance_reasons import REASONS, attendance_reason, reason_text, known_reason_for_missing

from tests.test_attendance_import import ALIASES


def test_corrupt_xls_is_a_controlled_error_not_a_500():
    for raw in (b"<html><body>not excel</body></html>", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 40):
        with pytest.raises(ValueError) as raised:
            parse_attendance_workbook(raw, "x.xls", "fingerprint", ALIASES)
        assert str(raised.value) == "invalid_or_unsupported_excel_workbook"


def test_reason_texts_exist_in_all_three_languages():
    assert "invalid_or_unsupported_excel_workbook" in REASONS
    for code, entry in REASONS.items():
        assert len(entry) == 3 and all(isinstance(t, str) and t for t in entry), code
    assert attendance_reason(ValueError("invalid_or_unsupported_excel_workbook"), "ar") != "invalid_or_unsupported_excel_workbook"


def test_english_backup_and_department_texts_are_localized():
    assert reason_text("No external backup drive has been configured.", "ar").startswith("لم يُحدد")
    shown = reason_text("Department files missing for the month: Kitchen, Security", "ar")
    assert "Department files" not in shown and "Kitchen, Security" in shown
    assert known_reason_for_missing(("Kitchen",), "zh").startswith("本月")


def test_pm_marker_arabic_and_english():
    from app.attendance_import import _time_tokens as t
    cases = {"5:02 م": 17, "5:02 ص": 5, "5:02 PM": 17, "5:02PM": 17, "٥:٠٢ م": 17, "5:02 مساءً": 17}
    for text, hour in cases.items():
        assert t(text)[0].hour == hour, text
    assert t("12:00 م")[0] == time(12, 0)
    assert t("12:30 ص")[0] == time(0, 30)
    assert t("12:15 AM")[0] == time(0, 15)
    assert t("12:15 PM")[0] == time(12, 15)


def test_roster_times_accept_arabic_digits():
    from app.security_roster import _as_time
    assert _as_time("٠٨:٠٠") == time(8, 0)


# ---- HTTP-level checks, reusing the employees-page fixture ----
from tests.test_employees_form_flow import (  # noqa: E402,F401
    ADMIN_PW, _add_form, _login, emp_client)
from sqlalchemy import select  # noqa: E402
from app.models import Employee  # noqa: E402


def _create(client, name, **extra):
    page = client.get("/employees")
    payload = dict(_add_form(page)["inputs"])
    payload.update({"full_name": name, "full_name_latin": "Test Person " + "".join(chr(97 + int(c)) for c in str(abs(hash(name)) % 1000)), "nationality": "egyptian", "department_id": "1",
                    "branch_id": "1", "position": "Reception", "hire_date": "2026-01-15",
                    "basic_salary": "5500", "daily_hours": "8"})
    payload.update(extra)
    r = client.post("/employees", data=payload, follow_redirects=False)
    return r


def test_item1_fingerprint_equal_after_digit_normalisation_is_refused(emp_client):
    _login(emp_client, "emp-admin", ADMIN_PW)
    assert _create(emp_client, "موظف أول", fingerprint_id="501").status_code == 303
    response = _create(emp_client, "موظف ثان", fingerprint_id="٥٠١")
    assert response.status_code == 409


def test_item1_fingerprint_equal_to_another_employee_code_is_refused(emp_client):
    _login(emp_client, "emp-admin", ADMIN_PW)
    assert _create(emp_client, "موظف أول").status_code == 303
    with emp_client.test_session_factory() as db:
        code = db.scalar(select(Employee.code))
    assert _create(emp_client, "موظف ثان", fingerprint_id=code).status_code == 409


def test_item9_daily_hours_that_round_to_zero_is_refused(emp_client):
    _login(emp_client, "emp-admin", ADMIN_PW)
    assert _create(emp_client, "موظف ساعات", daily_hours="0.0001").status_code in (400, 409, 422)
    with emp_client.test_session_factory() as db:
        assert db.scalar(select(Employee).where(Employee.full_name == "موظف ساعات")) is None


def test_item4_html_4xx_gets_friendly_page_and_json_keeps_json(emp_client):
    _login(emp_client, "emp-admin", ADMIN_PW)
    assert _create(emp_client, "موظف أول", national_id="29001010101010").status_code == 303
    page = emp_client.get("/employees")
    payload = dict(_add_form(page)["inputs"])
    payload.update({"full_name": "موظف ثان", "full_name_latin": "Other Person", "nationality": "egyptian", "department_id": "1",
                    "branch_id": "1", "position": "Reception", "hire_date": "2026-01-15",
                    "basic_salary": "5500", "daily_hours": "8", "national_id": "29001010101010"})
    html = emp_client.post("/employees", data=payload, headers={"accept": "text/html"}, follow_redirects=False)
    assert html.status_code == 409 and "<html" in html.text.lower() and '{"detail"' not in html.text
    js = emp_client.post("/employees", data=payload, headers={"accept": "application/json"}, follow_redirects=False)
    assert js.status_code == 409 and js.json()["detail"]


def test_item7_integrity_error_on_unique_key_is_a_409_not_a_500(emp_client):
    from sqlalchemy.exc import IntegrityError
    # The app this client drives, not whatever app.main holds now: an earlier test file may reload app.main, and a
    # probe registered on the reloaded app would answer 404 here.
    _app = emp_client.app
    @_app.get("/_race_probe")
    def probe():
        class O(Exception):
            sqlstate = "23505"
        raise IntegrityError("insert", {}, O("duplicate key value violates unique constraint employees_national_id_key"))
    try:
        _login(emp_client, "emp-admin", ADMIN_PW)
        r = emp_client.get("/_race_probe", headers={"accept": "text/html"})
        assert r.status_code == 409
    finally:
        _app.router.routes[:] = [x for x in _app.router.routes if getattr(x, "path", "") != "/_race_probe"]


def test_item8_database_down_answers_readably_and_health_stays_up(monkeypatch):
    import psycopg
    from fastapi.testclient import TestClient
    from app.main import app as _app
    import app.restore_lock as rl
    def refuse(*a, **k):
        raise psycopg.OperationalError("connection refused")
    monkeypatch.setattr(psycopg, "connect", refuse)
    monkeypatch.setattr(rl.psycopg, "connect", refuse, raising=False)
    with TestClient(_app, raise_server_exceptions=False) as c:
        assert c.get("/health").status_code == 200
        page = c.get("/login", headers={"accept": "text/html"})
        assert page.status_code == 503 and "قاعدة البيانات" in page.text
        assert c.get("/employees", headers={"accept": "application/json"}).status_code == 503


def test_item12_payroll_and_department_errors_are_split():
    import pathlib
    payroll = pathlib.Path("app/templates/payroll.html").read_text(encoding="utf-8")
    for key in ("create_unapproved", "create_exists", "create_earlier_open"):
        assert key in payroll
    depts = pathlib.Path("app/templates/leave_departments.html").read_text(encoding="utf-8")
    for key in ("export", "return", "compare", "import", "resolve"):
        assert f'error == "{key}"' in depts


def test_item1_auto_code_skips_a_number_used_as_a_fingerprint_id(emp_client):
    _login(emp_client, "emp-admin", ADMIN_PW)
    assert _create(emp_client, "موظف أول", fingerprint_id="MY-0002").status_code == 303
    assert _create(emp_client, "موظف ثان").status_code == 303
    with emp_client.test_session_factory() as db:
        codes = sorted(db.scalars(select(Employee.code)))
    assert "MY-0002" not in codes and len(codes) == 2


def test_item3_no_clock_in_at_all_is_labelled_incomplete_not_out_before_in():
    from app.attendance_reconciliation import reconcile_attendance_day
    pattern = {"id": 1, "start_time": time(15, 0), "end_time": time(23, 0)}
    r = reconcile_attendance_day(work_date=date(2026, 11, 3), shift_pattern=pattern, program_clock_in=None,
                                 program_clock_out=datetime(2026, 11, 3, 15, 0),
                                 fingerprint_punches=[datetime(2026, 11, 3, 15, 0)])
    assert "incomplete_attendance_endpoints" in r["issues"] and "clock_out_not_after_clock_in" not in r["issues"]

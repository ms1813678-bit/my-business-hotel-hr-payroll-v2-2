"""Scratch-database acceptance, run by test_g8j_search_settings_language_review through a throwaway database because it commits an admin account (accounts cannot be deleted). Item 8ج (real PostgreSQL, synthetic data only): review pins for search,
settings, the system language control, and cross-language consistency.

The ledger letter 8ج (review of search, settings, the language button and
consistency) had no recorded verification. These tests pin what the review
checked, without deciding any design question:

1. Employee search actually filters by name, code, national ID and phone.
2. Search controls render pure English and pure Chinese (no Arabic mixing);
   the audit-log search box is covered too.
3. The language control is the same three native names on login and in
   settings, marks the active language, and its own label translates.
4. Audit search finds rows by reason text.

Runs only against a loopback PostgreSQL (the configured DATABASE_URL); skips
on SQLite so the general suite is unchanged. The audit row with the G8J
marker is inserted once and left in place: the audit immutability trigger
forbids deleting it, and assertions below are presence-based so re-runs are
stable.
"""
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.db import SessionLocal, engine
from app.main import app
from app.models import AdminAccount, AuditLog, Department, Employee
from app.security import hash_password

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql" or engine.url.host not in {"127.0.0.1", "localhost"},
    reason="8ج review pins run on the real loopback PostgreSQL only",
)

PW = "G8j-Synthetic-Pass-123!"
USERNAME = "g8j-admin"
ARABIC = re.compile(r"[\u0600-\u06ff]")
AUDIT_MARKER = "G8J-AUDIT-SEARCH-MARKER"


def _csrf(page_text):
    match = re.search(r'name="csrf_token" value="([^"]+)"', page_text)
    assert match
    return match.group(1)


@pytest.fixture(scope="module")
def client():
    with SessionLocal() as db:
        if db.scalar(select(AdminAccount.id).where(AdminAccount.username == USERNAME)) is None:
            db.add(AdminAccount(
                username=USERNAME, password_hash=hash_password(PW),
                display_name="g8j synthetic", role="system_admin", active=True,
            ))
            db.commit()
    with TestClient(app, follow_redirects=False) as c:
        login_page = c.get("/login")
        response = c.post("/login", data={
            "username": USERNAME, "password": PW, "csrf_token": _csrf(login_page.text),
        })
        assert response.status_code == 303, response.status_code
        yield c


@pytest.fixture()
def search_employees():
    with SessionLocal() as db:
        dept = db.scalar(select(Department).where(Department.name == "G8J Search Dept"))
        if dept is None:
            dept = Department(name="G8J Search Dept", active=True)
            db.add(dept)
            db.flush()
        first = Employee(
            code="G8J-0001", full_name="G8J Search Target", department_id=dept.id,
            position="synthetic", hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
            nationality="egyptian", national_id="29001010111111", phone="01000001111",
        )
        second = Employee(
            code="G8J-0002", full_name="G8J Other Person", department_id=dept.id,
            position="synthetic", hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("5000"), daily_hours=Decimal("8"),
            nationality="egyptian", national_id="29002020222222", phone="01000002222",
        )
        db.add_all([first, second])
        db.commit()
    try:
        yield
    finally:
        with SessionLocal() as db:
            db.execute(delete(Employee).where(Employee.code.like("G8J-%")))
            db.execute(delete(Department).where(Department.name == "G8J Search Dept"))
            db.commit()


def test_employee_search_filters_by_name_code_national_id_and_phone(client, search_employees):
    for query, shown, hidden in [
        ("G8J Search Target", "G8J-0001", "G8J-0002"),
        ("G8J-0002", "G8J-0002", "G8J-0001"),
        ("29002020222222", "G8J-0002", "G8J-0001"),
        ("01000001111", "G8J-0001", "G8J-0002"),
    ]:
        page = client.get("/employees", params={"q": query})
        assert page.status_code == 200
        assert shown in page.text, query
        assert hidden not in page.text, query


def test_employee_search_box_renders_pure_english_and_chinese(client):
    expectations = {
        "en": "Search by name, code, national ID, or phone",
        "zh": "按姓名、工号、身份证号或电话搜索",
    }
    for language, expected in expectations.items():
        client.cookies.set("my_hr_language", language)
        page = client.get("/employees")
        assert page.status_code == 200
        match = re.search(r'<input name="q"[^>]*placeholder="([^"]*)"', page.text)
        assert match, language
        assert match.group(1) == expected, (language, match.group(1))
        assert not ARABIC.search(match.group(1)), language
    client.cookies.set("my_hr_language", "ar")


def test_audit_search_box_translates_and_search_filters(client):
    with SessionLocal() as db:
        if db.scalar(select(AuditLog.id).where(AuditLog.reason == AUDIT_MARKER)) is None:
            db.add(AuditLog(
                actor=USERNAME, action="g8j_synthetic_probe",
                entity_type="synthetic", entity_id="G8J-1", reason=AUDIT_MARKER,
            ))
            db.commit()
    expectations = {
        "en": "e.g. payroll or MY-0001",
        "zh": "例如：工资或 MY-0001",
    }
    for language, expected in expectations.items():
        client.cookies.set("my_hr_language", language)
        page = client.get("/settings/audit")
        assert page.status_code == 200
        match = re.search(r'<input name="q"[^>]*placeholder="([^"]*)"', page.text)
        assert match, language
        assert match.group(1) == expected, (language, match.group(1))
    client.cookies.set("my_hr_language", "ar")
    found = client.get("/settings/audit", params={"q": AUDIT_MARKER})
    assert found.status_code == 200 and AUDIT_MARKER in found.text
    missed = client.get("/settings/audit", params={"q": "G8J-NO-SUCH-ROW"})
    assert missed.status_code == 200 and AUDIT_MARKER not in missed.text


def test_language_control_is_consistent_between_login_and_settings(client):
    """The header picker names each language in the page's own language (Mo, 5 Dec 01:37; he
    re-confirmed it on 6 Dec 2026). So the Arabic login shows العربية / الإنجليزية / الصينية, never a second
    script, and login and settings carry the same picker. This replaces the assertion that every page carried
    the native names English and 中文."""
    page_names = {
        "ar": {"ar": "العربية", "en": "الإنجليزية", "zh": "الصينية"},
        "en": {"ar": "Arabic", "en": "English", "zh": "Chinese"},
        "zh": {"ar": "阿拉伯语", "en": "英语", "zh": "中文"},
    }
    login_page = TestClient(app).get("/login")
    assert 'class="language-picker"' in login_page.text
    login_picker = re.search(r'<details class="language-picker".*?</details>', login_page.text, flags=re.S)
    assert login_picker
    for code, name in page_names["ar"].items():
        assert f"/language/{code}" in login_picker.group(0), code
        assert name in login_picker.group(0), code
    for language in ("ar", "en", "zh"):
        client.cookies.set("my_hr_language", language)
        page = client.get("/settings")
        assert page.status_code == 200
        pickers = re.findall(r'<details class="language-picker".*?</details>', page.text, flags=re.S)
        assert pickers, language  # the settings page carries the header picker and its own copy of it
        for block in pickers:
            for code, name in page_names[language].items():
                assert f"/language/{code}" in block, (language, code)
                assert name in block, (language, name)
            assert block.count('aria-current="true"') == 1, language
        # Login and settings offer the same control, named the same way for the same page language. The login page is
        # read once in Arabic, so the Arabic blocks match it exactly and the other two must differ - the picker names
        # each language in the page's own language. This line read `... if language == "ar" else True` until 11 Dec 2026,
        # so on the English and Chinese runs it asserted True and measured nothing.
        if language == "ar":
            assert pickers[0] == login_picker.group(0)
        else:
            assert pickers[0] != login_picker.group(0), (language, pickers[0][:200])
    client.cookies.set("my_hr_language", "ar")


def test_settings_page_has_no_arabic_left_in_english_or_chinese(client):
    for language in ("en", "zh"):
        client.cookies.set("my_hr_language", language)
        page = client.get("/settings")
        assert page.status_code == 200
        content = page.text.split('<main class="content">')[1].split("<footer>")[0]
        content = re.sub(r"<a[^>]*data-no-translate[^>]*>.*?</a>", "", content, flags=re.S)
        assert not ARABIC.search(content), language
    client.cookies.set("my_hr_language", "ar")

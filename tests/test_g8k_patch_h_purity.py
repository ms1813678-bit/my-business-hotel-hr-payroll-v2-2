"""Patch H purity tests: the two confirmed reviewer leads from the part-2 sweep.

Lead 3 (advances.html): the submit guard's message lived inside a <script> tag,
which the translator skips (app/i18n.py skip set), and had no EN/ZH catalog
entry either, so it stayed Arabic in every language. The message now sits in a
hidden text node that the translator reaches, and the script reads it.

Lead 2 (employees.html): the add-department heading reused the Arabic key that
the audit log uses for "department created", so the heading read
"Department created" / "部门已创建". It now branches on the UI language, with
the Arabic branch byte-identical to before.
"""
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import app.main as main
from app.db import Base
from app.dependencies import require_employee_read, require_payroll_access
from app.i18n import translate_text
from app.models import AdminAccount, Department, Employee
from tests.shared_test_db import file_backed_engine

RULE_AR = "يجب أن يكون تاريخ طلب السلفة من يوم 15 إلى يوم 22 من الشهر."
RULE = {
    "ar": RULE_AR,
    "en": "The advance request date must be between day 15 and day 22 of the month.",
    "zh": "预支申请日期必须是当月的15日至22日。",
}
HEADING = {"ar": "إضافة قسم", "en": "Add department", "zh": "添加部门"}
ARABIC = re.compile(r"[\u0600-\u06FF]")
SCRIPT_BLOCK = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)
ALERT_CALL = re.compile(r"window\.(alert|confirm|prompt)\s*\(\s*(['\"])(.*?)\2", re.S)


def _admin(request: Request):
    """Stand-in for require_roles: the real dependency sets this state flag and
    the employees template gates its departments section on it."""
    request.state.admin_role = "system_admin"
    return AdminAccount(
        username="g8h-admin", active=True, role="system_admin", display_name="G8H Admin"
    )


@pytest.fixture()
def factory(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_g8k_patch_h_purity.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        department = Department(name="G8H قسم", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(
            code="G8H-0001", full_name="موظف اختبار G8H",
            department_id=department.id, position="موظف",
            hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        ))
    monkeypatch.setattr(main, "SessionLocal", factory)
    main.app.dependency_overrides[require_payroll_access] = _admin
    main.app.dependency_overrides[require_employee_read] = _admin
    yield factory
    main.app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _get(path, language):
    with TestClient(main.app) as client:
        if language != "ar":
            client.cookies.set("my_hr_language", language)
        return client.get(path)


def test_rule_message_is_in_the_catalog_for_en_and_zh():
    assert translate_text(RULE_AR, "en") == RULE["en"]
    assert translate_text(RULE_AR, "zh") == RULE["zh"]
    assert translate_text(RULE_AR, "ar") == RULE_AR


@pytest.mark.parametrize("language", ["en", "zh"])
def test_advances_page_translates_the_rule_message(factory, language):
    response = _get("/advances", language)
    assert response.status_code == 200
    assert RULE[language] in response.text
    assert RULE_AR not in response.text


def test_advances_page_keeps_the_arabic_rule_bytes(factory):
    response = _get("/advances", "ar")
    assert response.status_code == 200
    assert f'<span id="adv-request-date-rule" hidden>{RULE_AR}</span>' in response.text


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_advances_script_blocks_carry_no_arabic(factory, language):
    response = _get("/advances", language)
    blocks = SCRIPT_BLOCK.findall(response.text)
    assert blocks, "the advances page should still have its submit-guard script"
    for block in blocks:
        assert not ARABIC.search(block), block[:400]


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_employees_heading_uses_its_own_words(factory, language):
    response = _get("/employees", language)
    assert response.status_code == 200
    assert HEADING[language] in response.text
    if language != "ar":
        assert HEADING["ar"] not in response.text
        assert "Department created" not in response.text
        assert "部门已创建" not in response.text


def test_employees_heading_arabic_bytes_unchanged(factory):
    response = _get("/employees", "ar")
    assert f"<h3>{HEADING['ar']}</h3>" in response.text


def test_no_template_puts_arabic_inside_an_alert_call():
    """Static guard: no window.alert/confirm/prompt may carry an Arabic literal."""
    import glob

    offenders = []
    for path in sorted(glob.glob("app/templates/*.html")):
        source = open(path, encoding="utf-8").read()
        for match in ALERT_CALL.finditer(source):
            if ARABIC.search(match.group(3)):
                offenders.append(f"{path}: {match.group(3)[:60]}")
    assert not offenders, offenders

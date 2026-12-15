"""Patch I purity tests: Arabic that the translator never reached.

Found by rendering every parameterless GET page with an empty database in EN and
ZH and looking for Arabic. Four real breaks, all of them text the translator
skips or attributes it never looked at:
- staff_actions.html optgroup labels (a `label` attribute was not translated),
- accounts.html / attendance_review.html data-label attributes (responsive table
  labels shown by CSS),
- report_view.html's breakdown toggle, which rewrote its own text from Arabic
  strings inside a <script> block,
- employees.html's photo alt text.
"""
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import app.main as main
import app.dependencies as deps
from app.db import Base
from app.dependencies import get_current_admin
from app.i18n import translate_html
from app.models import AdminAccount, Department, Employee
from tests.shared_test_db import file_backed_engine

ARABIC = re.compile(r"[\u0600-\u06FF]")
SCRIPT_BLOCK = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)


def _admin(request: Request):
    request.state.admin_role = "system_admin"
    return AdminAccount(
        username="g8i-admin", active=True, role="system_admin", display_name="G8I Admin"
    )


@pytest.fixture()
def factory(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_g8k_patch_i_attribute_purity.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory.begin() as db:
        department = Department(name="G8I قسم", active=True)
        db.add(department)
        db.flush()
        db.add(Employee(
            code="G8I-0001", full_name="موظف G8I",
            department_id=department.id, position="موظف",
            hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
            photo_path="G8I-0001.jpg",
        ))
    monkeypatch.setattr(main, "SessionLocal", factory)
    for name in dir(deps):
        obj = getattr(deps, name)
        if name.startswith("require_") and callable(obj):
            main.app.dependency_overrides[obj] = _admin
    main.app.dependency_overrides[get_current_admin] = _admin
    yield factory
    main.app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _get(path, language):
    with TestClient(main.app) as client:
        if language != "ar":
            client.cookies.set("my_hr_language", language)
        return client.get(path)


def test_label_and_data_label_attributes_are_translated():
    assert 'label="Sanctions"' in translate_html('<optgroup label="الجزاءات">', "en")
    assert 'label="处罚"' in translate_html('<optgroup label="الجزاءات">', "zh")
    assert 'data-label="Account"' in translate_html('<td data-label="الحساب">', "en")
    assert 'data-label="账户"' in translate_html('<td data-label="الحساب">', "zh")


def test_value_name_action_href_are_never_translated():
    source = '<input name="الموظف" value="الموظف" placeholder="الموظف">'
    out = translate_html(source, "en")
    assert 'name="الموظف"' in out
    assert 'value="الموظف"' in out
    assert 'placeholder="Employee"' in out


@pytest.mark.parametrize("language", ["en", "zh"])
def test_staff_actions_optgroups_translate(factory, language):
    response = _get("/staff-actions", language)
    assert response.status_code == 200
    assert "الجزاءات" not in response.text
    assert "المكافآت" not in response.text


def test_staff_actions_optgroup_arabic_bytes_unchanged(factory):
    response = _get("/staff-actions", "ar")
    assert '<optgroup label="الجزاءات">' in response.text
    assert '<optgroup label="المكافآت">' in response.text


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_report_view_toggle_script_carries_no_arabic(factory, language):
    response = _get("/reports/view", language)
    assert response.status_code == 200
    for block in SCRIPT_BLOCK.findall(response.text):
        assert not ARABIC.search(block), block[:300]


@pytest.mark.parametrize("language", ["en", "zh"])
def test_report_view_toggle_labels_are_translated(factory, language):
    response = _get("/reports/view", language)
    expected = {"en": ("How was this calculated?", "Hide detail"),
                "zh": ("这笔金额是如何计算的？", "隐藏明细")}[language]
    assert f'<span id="bd-toggle-open" hidden>{expected[0]}</span>' in response.text
    assert f'<span id="bd-toggle-close" hidden>{expected[1]}</span>' in response.text


def test_report_view_toggle_arabic_bytes_unchanged(factory):
    response = _get("/reports/view", "ar")
    assert '<span id="bd-toggle-open" hidden>كيف تم التجميع؟</span>' in response.text
    assert '<span id="bd-toggle-close" hidden>إخفاء التفصيل</span>' in response.text


@pytest.mark.parametrize("language", ["en", "zh"])
def test_employee_photo_alt_label_is_translated(factory, language):
    """The label is UI text; the name after it is employee data and passes through."""
    response = _get("/employees", language)
    prefix = {"en": 'alt="Photo of ', "zh": 'alt="照片 '}[language]
    assert prefix in response.text


def test_employee_photo_alt_arabic_bytes_unchanged(factory):
    response = _get("/employees", "ar")
    assert 'alt="صورة ' in response.text


def test_payroll_partial_period_shows_the_refusal_and_names_the_month(factory):
    """Mo, 6 Dec 2026: a payroll period that is not whole is refused, and the page says which months must be whole.

    The default period is not partial any more (payroll opens on the last complete month), so this is the case HR
    creates by choosing a partial range himself.
    """
    with TestClient(main.app) as client:
        refused = client.get(
            "/reports/view",
            params={"report_type": "payroll", "period": "custom",
                    "start_date": "2026-11-05", "end_date": "2026-11-30"},
            follow_redirects=False,
        )
        assert refused.status_code == 303
        assert refused.headers["location"].startswith("/reports?error=partial_month&months=2026-11")
        page = client.get(refused.headers["location"]).text
    assert "الشهر يجب أن يكون كاملًا" in page
    assert "الأشهر التي يجب أن تكون كاملة" in page and "2026-11" in page

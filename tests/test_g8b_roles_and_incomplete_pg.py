"""Group 8ب on real PostgreSQL routes (synthetic data): (1) the assistant is system-admin only, so
finance / assistant-manager accounts never receive salary text from it; (2) "how many employees are
incomplete" answers with a count only."""
import re
from datetime import date
from decimal import Decimal

import pytest

import app.ai_hr_queries as hq
from app.models import AdminAccount, Department, Employee
from app.security import hash_password
from tests.g8b_page_helpers import page_text
from tests.test_g8b_ai_page_languages_pg import clean_memory  # noqa: F401
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

PW = "Role-Test-Password-123!"
# The stored figure and the printed one are two different strings: the record holds 7777.00, and the screen prints
# money with a thousands separator. Asserting the stored shape against the page made the positive test fail and, worse,
# made every "the salary is not in this response" assertion vacuous (Main, 10 Dec 2026).
SALARY_STORED = "7777.00"
SALARY = "7,777.00"


def _login_as(c, user):
    c.cookies.clear()
    r = c.post("/login", data={"username": user, "password": PW, "csrf_token": _csrf(c.get("/login"))},
               follow_redirects=False)
    return r


def _seed(pgapp, monkeypatch=None):
    if monkeypatch is not None:   # the AI query layer opens its own sessions; point them at the test DB
        monkeypatch.setattr(hq, "SessionLocal", pgapp.factory)
    with pgapp.factory.begin() as db:
        for name, role in (("fin-user", "finance"), ("asst-user", "assistant_manager")):
            db.add(AdminAccount(username=name, password_hash=hash_password(PW), role=role, active=True,
                                display_name=name))
        dept = db.query(Department).first()
        db.add(Employee(code="MY-7001", full_name="Salary Target", department_id=dept.id, position="x",
                        hire_date=date(2026, 1, 1), status="active", basic_salary=Decimal(SALARY_STORED),
                        daily_hours=Decimal(8)))
        for i in (1, 2):
            db.add(Employee(code=f"MY-800{i}", full_name=f"Incomplete Person{i}", department_id=dept.id,
                            position="x", hire_date=date(2026, 1, 1), status="incomplete",
                            basic_salary=Decimal("5555.00"), daily_hours=Decimal(8)))


ASK = {"ar": "بيانات الموظف MY-7001", "en": "MY-7001 employee profile", "zh": "员工资料 MY-7001"}


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
@pytest.mark.parametrize("user", ["fin-user", "asst-user"])
def test_finance_and_assistant_accounts_cannot_reach_the_assistant_or_its_salary_text(pgapp, clean_memory, user, lang):
    _seed(pgapp)
    r = _login_as(pgapp, user)
    assert r.status_code == 303
    pgapp.cookies.set("my_hr_language", lang)
    got = pgapp.get("/ai", follow_redirects=False)
    assert got.status_code in (302, 303, 307, 401, 403) and SALARY not in got.text
    csrf = _csrf(pgapp.get("/login")) if got.status_code != 200 else ""
    post = pgapp.post("/ai", data={"question": ASK[lang], "csrf_token": csrf}, follow_redirects=False)
    assert post.status_code in (302, 303, 307, 400, 401, 403) and SALARY not in post.text
    for path in ("/ai/review", "/ai/approve", "/ai/reject"):
        x = pgapp.post(path, data={"token": "x", "csrf_token": csrf}, follow_redirects=False)
        assert x.status_code in (302, 303, 307, 400, 401, 403, 422) and SALARY not in x.text


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_system_admin_does_get_the_salary_line_by_design(pgapp, clean_memory, monkeypatch, lang):
    """Documents the designed behaviour the role gate protects: the employee report includes base salary."""
    _seed(pgapp, monkeypatch)
    _login(pgapp)
    pgapp.cookies.set("my_hr_language", lang)
    page = pgapp.get("/ai")
    r = pgapp.post("/ai", data={"question": ASK[lang], "csrf_token": _csrf(page)})
    assert r.status_code == 200 and SALARY in r.text


INC = {"ar": "كم عدد الموظفين غير المكتملين؟", "en": "How many employees are incomplete?",
       "zh": "有多少员工资料不完整？"}


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_incomplete_employee_question_gets_a_count_only(pgapp, clean_memory, monkeypatch, lang):
    _seed(pgapp)
    monkeypatch.setattr(hq, "SessionLocal", pgapp.factory)
    out = hq.answer_structured_hr_query(INC[lang], language=lang)
    assert re.search(r"(?<!\d)2(?!\d)", out), out
    for leak in ("Incomplete Person", "MY-800", "5555", "Salary Target", "7777"):
        assert leak not in out
    assert hq.is_structured_hr_query(INC[lang])


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_incomplete_count_goes_through_the_page_too(pgapp, clean_memory, monkeypatch, lang):
    _seed(pgapp, monkeypatch)
    _login(pgapp)
    pgapp.cookies.set("my_hr_language", lang)
    page = pgapp.get("/ai")
    r = pgapp.post("/ai", data={"question": INC[lang], "csrf_token": _csrf(page)})
    body = page_text(r.text)
    assert r.status_code == 200 and "Incomplete Person" not in r.text and "MY-800" not in r.text
    assert {"ar": "غير مكتملي البيانات", "en": "incomplete records", "zh": "资料不完整的员工数"}[lang] in body


def test_plain_active_count_question_is_unchanged(pgapp, clean_memory, monkeypatch):
    _seed(pgapp)
    monkeypatch.setattr(hq, "SessionLocal", pgapp.factory)
    out = hq.answer_structured_hr_query("How many active employees are there?", language="en")
    assert "Active employees right now" in out and "incomplete" not in out.lower()


def test_zh_employee_record_wording_is_not_mistaken_for_salary():
    assert hq.is_employee_count_request("有多少员工资料不完整？")
    assert not hq.is_employee_count_request("有多少员工的工资？")


@pytest.mark.parametrize("lang,q", [("ar", "بيانات الموظف MY-8001"), ("en", "MY-8001 employee profile"),
                                    ("zh", "员工资料 MY-8001"),
                                    ("en", "Incomplete Person1 employee profile")])
def test_lookup_of_an_incomplete_employee_by_code_or_name_reveals_nothing(pgapp, clean_memory, monkeypatch, lang, q):
    _seed(pgapp, monkeypatch)
    out = hq.answer_structured_hr_query(q, language=lang)
    for leak in ("Incomplete Person", "5555", "MY-8001 —"):
        assert leak not in out, out

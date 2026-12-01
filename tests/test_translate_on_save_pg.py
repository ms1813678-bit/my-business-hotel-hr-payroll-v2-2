"""Mo, 1 Dec 12:48: no review step. The server translates the empty languages on save and stores them.
Typed text is never overwritten; when nothing can translate it the save is refused (no partial language).
Real PostgreSQL, synthetic data, the local model is stubbed."""
import pytest
from sqlalchemy import text

import app.translate_suggest as ts
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _tok(pgapp):
    return _csrf(pgapp.get("/employees"))


_FACTORY = {}


@pytest.fixture(autouse=True)
def _bind(request):
    _FACTORY["f"] = request.getfixturevalue("pgapp").factory  # the test database the app writes to
    yield


def _row(sql, **kw):
    with _FACTORY["f"]() as db:
        return db.execute(text(sql), kw).mappings().first()


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    def boom(system, user):
        raise RuntimeError("model not installed")
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", boom)
    ts._cache.clear()


def test_department_saved_with_glossary_translation_and_audited(pgapp):
    _login(pgapp)
    r = pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "الأمن"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]
    d = _row("select name, name_en, name_zh from departments where name='الأمن'")
    assert (d["name_en"], d["name_zh"]) == ("Security", "安保")
    a = _row("select new_value from audit_logs where action like 'department%' order by id desc limit 1")
    assert "auto_translated=en,zh" in a["new_value"]


def test_typed_text_is_never_overwritten(pgapp):
    _login(pgapp)
    pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "الأمن", "name_en": "Guards"}, follow_redirects=False)
    d = _row("select name_en, name_zh from departments where name='الأمن'")
    assert (d["name_en"], d["name_zh"]) == ("Guards", "安保")


def test_model_translation_is_saved_when_not_in_glossary(pgapp, monkeypatch):
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", lambda s, u: {"en": "Laundry", "zh": "洗衣房"})
    _login(pgapp)
    pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "المغسلة"}, follow_redirects=False)
    d = _row("select name_en, name_zh from departments where name='المغسلة'")
    assert (d["name_en"], d["name_zh"]) == ("Laundry", "洗衣房")


def test_untranslatable_term_is_refused_and_nothing_is_saved(pgapp):
    _login(pgapp)
    r = pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "المغسلة"}, follow_redirects=False)
    assert r.status_code == 400
    assert _row("select 1 as x from departments where name='المغسلة'") is None


def test_partial_model_answer_is_refused_not_half_saved(pgapp, monkeypatch):
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", lambda s, u: {"en": "Laundry", "zh": "laundry"})
    _login(pgapp)
    r = pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "المغسلة"}, follow_redirects=False)
    assert r.status_code == 400 and _row("select 1 as x from departments where name='المغسلة'") is None


def test_failed_model_reply_is_not_cached(monkeypatch):
    calls = []
    def flaky(s, u):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("asleep")
        return {"en": "Laundry", "zh": "洗衣房"}
    ts._cache.clear()
    assert ts.suggest("المغسلة", "ar", "branch", ask=flaky)["source"] == "none"
    assert ts.suggest("المغسلة", "ar", "branch", ask=flaky)["source"] == "model"
    assert len(calls) == 2


def test_branch_and_leave_type_and_edit(pgapp, monkeypatch):
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", lambda s, u: {"en": "Gym", "zh": "健身房"})
    _login(pgapp)
    pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "الأمن"}, follow_redirects=False)
    did = _row("select id from departments where name='الأمن'")["id"]
    pgapp.post("/branches", data={"csrf_token": _tok(pgapp), "department_id": str(did), "name": "النادي"}, follow_redirects=False)
    b = _row("select id, name_en, name_zh from branches where name='النادي'")
    assert (b["name_en"], b["name_zh"]) == ("Gym", "健身房")
    # edit: changing the Arabic name with blank EN/ZH translates again, never touching typed values
    pgapp.post(f"/branches/{b['id']}/edit", data={"csrf_token": _tok(pgapp), "department_id": str(did),
               "name": "النادي الرياضي", "name_en": "", "name_zh": "", "active": "true"}, follow_redirects=False)
    assert _row("select name_en from branches where id=:i", i=b["id"])["name_en"] == "Gym"
    pgapp.post("/leave/types", data={"csrf_token": _tok(pgapp), "code": "study", "name_ar": "إجازة دراسة"}, follow_redirects=False)
    lt = _row("select name_en, name_zh from leave_types where code='study'")
    assert lt is not None and (lt["name_en"], lt["name_zh"]) == ("Gym", "健身房")  # stub answers, only the save path matters


def test_employee_create_translates_title_and_latin_name(pgapp, monkeypatch):
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", lambda s, u: {"en": "Mohamed Hosny"})
    _login(pgapp)
    pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "الأمن"}, follow_redirects=False)
    did = _row("select id from departments where name='الأمن'")["id"]
    r = pgapp.post("/employees", data={
        "csrf_token": _tok(pgapp), "full_name": "محمد حسني", "nationality": "egyptian", "department_id": str(did),
        "position": "مشرف وردية", "hire_date": "2026-01-15", "basic_salary": "5500", "daily_hours": "8"},
        follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:300]
    e = _row("select full_name_latin, position_en, position_zh from employees where full_name='محمد حسني'")
    assert (e["full_name_latin"], e["position_en"], e["position_zh"]) == ("Mohamed Hosny", "Shift Supervisor", "班次主管")


def test_employee_without_any_translation_is_refused(pgapp):
    _login(pgapp)
    pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "الأمن"}, follow_redirects=False)
    did = _row("select id from departments where name='الأمن'")["id"]
    r = pgapp.post("/employees", data={
        "csrf_token": _tok(pgapp), "full_name": "محمد حسني", "nationality": "egyptian", "department_id": str(did),
        "position": "وظيفة غريبة", "hire_date": "2026-01-15", "basic_salary": "5500", "daily_hours": "8"},
        follow_redirects=False)
    assert r.status_code == 400 and _row("select 1 as x from employees where full_name='محمد حسني'") is None

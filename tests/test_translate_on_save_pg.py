"""Save-time translation is deterministic: the server fills the empty languages from built-in rules.

No model is ever called on the save path. A language that no rule can fill stays empty and the row is flagged, so the
save never waits and never stores a wrong-language value. Real PostgreSQL, synthetic data.
"""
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
        raise AssertionError("the save path must never call the model")
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", boom)
    ts._cache.clear()


def _department(pgapp, name="Front Office"):
    pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": name}, follow_redirects=False)
    return str(_row("select id from departments where name=:n", n=name)["id"])


def test_department_name_is_english_only(pgapp):
    _login(pgapp)
    r = pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "الأمن"}, follow_redirects=False)
    assert r.status_code == 400
    assert _row("select 1 as x from departments where name='الأمن'") is None


def test_department_is_saved_in_english_and_audited(pgapp):
    _login(pgapp)
    r = pgapp.post("/departments", data={"csrf_token": _tok(pgapp), "name": "Security"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]
    d = _row("select name, name_en from departments where name='Security'")
    assert (d["name"], d["name_en"]) == ("Security", "Security")
    a = _row("select new_value from audit_logs where action like 'department%' order by id desc limit 1")
    assert "Security" in a["new_value"]


def test_branch_is_not_filled_on_save_even_when_the_catalog_has_it(pgapp):
    _login(pgapp)
    did = _department(pgapp)
    r = pgapp.post("/branches", data={"csrf_token": _tok(pgapp), "department_id": did, "name": "الاستقبال"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]
    b = _row("select name_en, name_zh from branches where name='الاستقبال'")
    # Mo, 2 Dec 21:56: a suggestion, not a save-time fill. The form suggests; the server saves what was sent.
    assert b is not None and not b["name_en"] and not b["name_zh"]
    page = pgapp.get("/employees").text
    assert 'data-tr-kind="branch"' in page


def test_branch_edit_does_not_fill_missing_languages(pgapp):
    import uuid
    nm = 'مطبخ ' + uuid.uuid4().hex[:6]
    _login(pgapp)
    did = _department(pgapp, "Front Office")
    pgapp.post("/branches", data={"csrf_token": _tok(pgapp), "department_id": did, "name": nm}, follow_redirects=False)
    bid = _row("select id from branches where name=:n", n=nm)["id"]
    nm2 = "الاستقبال " + uuid.uuid4().hex[:6]  # a renamed branch whose start is in the catalog
    r = pgapp.post(f"/branches/{bid}/edit", data={"csrf_token": _tok(pgapp), "department_id": did, "name": nm2,
                                                  "active": "true"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]
    b = _row("select name_en, name_zh from branches where id=:i", i=bid)
    assert not b["name_en"] and not b["name_zh"]


def test_branch_without_a_catalog_hit_stays_empty_and_still_saves(pgapp):
    _login(pgapp)
    did = _department(pgapp, "Housekeeping")
    r = pgapp.post("/branches", data={"csrf_token": _tok(pgapp), "department_id": did, "name": "فرع الزمالك"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]  # a gap never blocks the save
    b = _row("select name_en, name_zh from branches where name='فرع الزمالك'")
    assert b is not None and not b["name_en"] and not b["name_zh"]  # left empty (flagged "needs translation"), never a guess


def test_typed_branch_names_are_never_overwritten(pgapp):
    _login(pgapp)
    did = _department(pgapp, "Front Office")
    pgapp.post("/branches", data={"csrf_token": _tok(pgapp), "department_id": did, "name": "الاستقبال",
                                  "name_en": "Guards", "name_zh": "安保"}, follow_redirects=False)
    b = _row("select name_en, name_zh from branches where name='الاستقبال'")
    assert (b["name_en"], b["name_zh"]) == ("Guards", "安保")


def test_leave_type_needs_only_the_arabic_name(pgapp):
    _login(pgapp)
    r = pgapp.post("/leave/types", data={"csrf_token": _tok(pgapp), "code": "study", "name_ar": "دراسة"}, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]
    lt = _row("select name_ar, name_en, name_zh from leave_types where code='study'")
    assert lt is not None and lt["name_ar"] == "دراسة"


def test_employee_name_is_arabic_only_and_the_latin_spelling_is_not_filled_on_save(pgapp):
    _login(pgapp)
    did = _department(pgapp)
    base = {"nationality": "egyptian", "department_id": did, "position": "Shift Supervisor",
            "hire_date": "2026-01-15", "basic_salary": "5500", "daily_hours": "8"}
    refused = pgapp.post("/employees", data={"csrf_token": _tok(pgapp), "full_name": "Mohamed Hosny", **base}, follow_redirects=False)
    assert refused.status_code == 400
    ok = pgapp.post("/employees", data={"csrf_token": _tok(pgapp), "full_name": "محمد حسني", **base}, follow_redirects=False)
    assert ok.status_code in (302, 303), ok.text[:300]
    e = _row("select full_name_latin, position, position_en, position_zh from employees where full_name='محمد حسني'")
    assert not e["full_name_latin"]  # Mo, 2 Dec 21:56: suggested in the form, never filled on save; empty never blocks
    typed = pgapp.post("/employees", data={"csrf_token": _tok(pgapp), "full_name": "أحمد علي", "full_name_latin": "Ahmed Aly", **base}, follow_redirects=False)
    assert typed.status_code in (302, 303)
    assert _row("select full_name_latin from employees where full_name='أحمد علي'")["full_name_latin"] == "Ahmed Aly"
    assert (e["position"], e["position_en"], e["position_zh"]) == ("Shift Supervisor", "Shift Supervisor", None)


def test_job_title_must_be_english(pgapp):
    _login(pgapp)
    did = _department(pgapp)
    r = pgapp.post("/employees", data={"csrf_token": _tok(pgapp), "full_name": "محمد حسني", "nationality": "egyptian",
                                       "department_id": did, "position": "مشرف وردية", "hire_date": "2026-01-15",
                                       "basic_salary": "5500", "daily_hours": "8"}, follow_redirects=False)
    assert r.status_code == 400
    assert _row("select 1 as x from employees where full_name='محمد حسني'") is None


def test_an_admin_can_complete_a_flagged_leave_type(pgapp):
    _login(pgapp)
    pgapp.post("/leave/types", data={"csrf_token": _tok(pgapp), "code": "study", "name_ar": "دراسة"}, follow_redirects=False)
    tid = _row("select id from leave_types where code='study'")["id"]
    r = pgapp.post(f"/leave/types/{tid}/names", data={"csrf_token": _tok(pgapp), "name_en": "Study", "name_zh": "学习假"},
                   follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:200]
    lt = _row("select name_en, name_zh from leave_types where id=:i", i=tid)
    assert (lt["name_en"], lt["name_zh"]) == ("Study", "学习假")
    a = _row("select new_value from audit_logs where action='leave_type_names_completed' order by id desc limit 1")
    assert "Study" in a["new_value"]


def test_completing_an_unknown_leave_type_returns_404(pgapp):
    _login(pgapp)
    r = pgapp.post("/leave/types/999999/names", data={"csrf_token": _tok(pgapp), "name_en": "Study"}, follow_redirects=False)
    assert r.status_code == 404


def test_person_names_are_spelled_by_the_built_in_rules(pgapp):
    result = ts.suggest("محمد حسني", "ar", "person_name")
    assert result["suggestions"] == {"en": "Mohamed Hosny"}
    assert result["source"] in ("glossary", "rules")

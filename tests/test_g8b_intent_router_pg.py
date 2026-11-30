"""Group 8ب: POST /ai with the router on real PostgreSQL routes (synthetic data, no model)."""
import pytest
from sqlalchemy import text

from tests.test_g8b_ai_page_helpers import page_text
from tests.test_g8b_ai_page_languages_pg import clean_memory  # noqa: F401
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _post(c, q, **extra):
    r = c.get("/ai")
    return c.post("/ai", data={"question": q, "csrf_token": _csrf(r), **extra})


def test_unsure_question_shows_buttons_and_stores_nothing(pgapp, clean_memory):
    _login(pgapp)
    r = _post(pgapp, "هو احنا كام نفر في الشركة")
    assert r.status_code == 200
    assert 'name="intent" value="count"' in r.text and "عدد الموظفين" in page_text(r.text)
    from app.db import SessionLocal
    with SessionLocal() as db:
        n = db.scalar(text("SELECT count(*) FROM ai_conversation_messages WHERE actor='pg-admin'"))
    assert n == 0


def test_button_runs_only_the_chosen_read_report(pgapp, clean_memory):
    _login(pgapp)
    r = _post(pgapp, "هو احنا كام نفر في الشركة", intent="count")
    assert r.status_code == 200 and "Traceback" not in r.text
    assert 'name="intent"' not in r.text


def test_forged_intent_is_ignored(pgapp, clean_memory, monkeypatch):
    import app.main as m
    calls = []
    monkeypatch.setattr(m, "answer_for_intent", lambda i, q, language="ar": calls.append(i) or "x")
    _login(pgapp)
    _post(pgapp, "صباح الخير", intent="drop_all")
    _post(pgapp, "صباح الخير", intent="payroll_approve")
    assert calls == []


def test_command_question_never_reaches_the_router(pgapp, clean_memory, monkeypatch):
    import app.main as m
    from app import ai_intent_router
    monkeypatch.setattr(m, "answer_for_intent", lambda *a, **k: pytest.fail("router path used for a write command"))
    monkeypatch.setattr(ai_intent_router, "decide", lambda q: pytest.fail("router consulted for a write command"))
    _login(pgapp)
    r = _post(pgapp, "أضف جزاء على الموظف MY-0001", intent="count")
    assert r.status_code == 200


def test_answer_for_intent_rejects_everything_but_read_intents():
    from app.ai_hr_queries import answer_for_intent
    for bad in ("", "approve", "none", "howto", "delete", "payroll; drop"):
        with pytest.raises(ValueError):
            answer_for_intent(bad, "x")


def test_confident_question_runs_with_understood_as_prefix(pgapp, clean_memory):
    _login(pgapp)
    r = _post(pgapp, "مين مجاش شغل النهارده")
    body = page_text(r.text)
    assert r.status_code == 200 and "Traceback" not in r.text
    assert "فهمت سؤالك كـ «تحليل الحضور»" in body
    assert 'name="intent"' not in r.text  # no buttons on a confident run
    from app.db import SessionLocal
    with SessionLocal() as db:
        n = db.scalar(text("SELECT count(*) FROM ai_conversation_messages WHERE actor='pg-admin'"))
    assert n == 2  # the usual question + answer pair, nothing extra


def test_write_like_phrase_missed_by_the_gate_gets_no_report_over_http(pgapp, clean_memory):
    _login(pgapp)
    r = _post(pgapp, "3ayez a3mel egaza le mahmoud")
    assert r.status_code == 200 and "Traceback" not in r.text
    assert "فهمت سؤالك" not in page_text(r.text) and 'name="intent"' not in r.text


def test_direct_call_without_intent_argument_uses_the_form_default_safely(monkeypatch):
    """tests/test_ai_route_errors.py calls main.ai_ask(...) directly, so `intent` is the raw Form default object."""
    from types import SimpleNamespace
    from starlette.requests import Request
    import app.main as m
    monkeypatch.setattr(m, "recent_memory", lambda *a: [])
    monkeypatch.setattr(m, "local_model_status", lambda *a: {"available": False, "message": "", "model": "Local"})
    monkeypatch.setattr(m, "build_smart_scan", lambda *a: [])
    monkeypatch.setattr(m, "get_csrf_token", lambda r: "t")
    monkeypatch.setattr(m, "record_exchange", lambda *a, **k: None)
    req = Request({"type": "http", "method": "POST", "path": "/ai", "headers": [], "query_string": b"",
                   "state": {"language": "ar", "admin_role": "system_admin"}, "app": m.app,
                   "scheme": "http", "server": ("t", 80), "client": ("1.1.1.1", 1), "root_path": ""})
    admin = SimpleNamespace(username="synthetic", display_name="Synthetic", role="system_admin")
    resp = m.ai_ask(req, question="هو احنا كام نفر في الشركة", admin=admin)  # no intent argument
    assert resp.status_code == 200 and 'name="intent" value="count"' in bytes(resp.body).decode("utf-8")

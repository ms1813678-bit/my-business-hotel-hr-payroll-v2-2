"""POST /translate-suggest on real PostgreSQL: login, CSRF, glossary, model fallback. Synthetic data."""
import app.translate_suggest as ts
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401


def _post(pgapp, token, **data):
    return pgapp.post("/translate-suggest", data={"csrf_token": token, **data})


def test_glossary_suggestion_needs_login_and_csrf(pgapp):
    anon = pgapp.post("/translate-suggest", data={"text": "الأمن", "source": "ar", "kind": "department"},
                      follow_redirects=False)
    assert anon.status_code in (302, 303, 401, 403)
    _login(pgapp)
    token = _csrf(pgapp.get("/employees"))
    assert pgapp.post("/translate-suggest", data={"text": "الأمن", "source": "ar", "kind": "department"}).status_code == 403
    r = _post(pgapp, token, text="الأمن", source="ar", kind="department")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json() == {"source": "glossary", "suggestions": {"en": "Security", "zh": "安保"}}


def test_model_absent_returns_empty_suggestions(pgapp, monkeypatch):
    def boom(system, user):
        raise RuntimeError("model not installed")
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", boom)
    ts._cache.clear()
    _login(pgapp)
    token = _csrf(pgapp.get("/employees"))
    r = _post(pgapp, token, text="المغسلة", source="ar", kind="branch")
    assert r.status_code == 200 and r.json() == {"source": "none", "suggestions": {}}


def test_model_suggestion_is_validated_and_nothing_is_saved(pgapp, monkeypatch):
    from app.db import SessionLocal
    from sqlalchemy import text
    monkeypatch.setattr("app.ai_assistant.ask_local_model_json", lambda s, u: {"en": "Laundry", "zh": "洗衣房"})
    ts._cache.clear()
    _login(pgapp)
    token = _csrf(pgapp.get("/employees"))
    with SessionLocal() as db:
        before = db.execute(text("select count(*) from departments")).scalar()
    r = _post(pgapp, token, text="المغسلة", source="ar", kind="department")
    assert r.json() == {"source": "model", "suggestions": {"en": "Laundry", "zh": "洗衣房"}}
    with SessionLocal() as db:
        assert db.execute(text("select count(*) from departments")).scalar() == before


def test_rate_limited_route(pgapp, monkeypatch):
    _login(pgapp)
    token = _csrf(pgapp.get("/employees"))
    monkeypatch.setattr(ts, "RATE_LIMIT", 2)
    ts._hits.clear()
    codes = [_post(pgapp, token, text="الأمن", source="ar", kind="department").status_code for _ in range(3)]
    assert codes == [200, 200, 429]

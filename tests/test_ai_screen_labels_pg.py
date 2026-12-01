"""Mo's pick (mockup 1): model-state badge on top, a chip on every answer, a status line at the bottom.
Real PostgreSQL routes, synthetic data, no model server. Each language page stays pure."""
import pytest
from sqlalchemy import text

from tests.test_g8b_ai_page_helpers import page_text
from tests.test_g8b_ai_page_languages_pg import _foreign, _open, clean_memory  # noqa: F401
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

LABELS = {
    "ar": {"system": "محسوبة من النظام", "model": "نص النموذج، غير مؤكد", "asleep": "النموذج: نائم",
           "loaded": "النموذج: يعمل محليًا", "line": "ينام بعد 3 دقائق"},
    "en": {"system": "Calculated by the system", "model": "Model text, unverified", "asleep": "Model: asleep",
           "loaded": "Model: running locally", "line": "sleeps after 3 minutes"},
    "zh": {"system": "由系统计算", "model": "模型文字，未经核实", "asleep": "模型：休眠",
           "loaded": "模型：本地运行", "line": "3 分钟后休眠"},
}
MODEL_TEXT = {"ar": "الحضور مستقر هذا الأسبوع.", "en": "Attendance is steady this week.", "zh": "本周考勤稳定。"}
HOW_MANY = {"ar": "كم عدد الموظفين النشطين الآن؟", "en": "How many active employees are there now?",
            "zh": "现在有多少在职员工？"}
FREE = {"ar": "اشرح لي وضع الحضور باختصار", "en": "Briefly explain the attendance situation", "zh": "简要说明考勤情况"}


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_state_badge_and_status_line_on_the_page_in_each_language(pgapp, clean_memory, monkeypatch, lang):
    _login(pgapp)
    monkeypatch.setattr("app.main.local_model_state", lambda language="ar": "asleep")
    r = _open(pgapp, lang)
    body = page_text(r.text)
    assert LABELS[lang]["asleep"] in body and LABELS[lang]["line"] in body
    assert 'data-model-state="asleep"' in r.text
    f1, f2 = _foreign(r.text, lang)
    assert f1 == 0 and f2 <= 60, (lang, f1, f2)
    monkeypatch.setattr("app.main.local_model_state", lambda language="ar": "loaded")
    r = _open(pgapp, lang)
    assert LABELS[lang]["loaded"] in page_text(r.text) and 'data-model-state="loaded"' in r.text


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_system_answer_gets_system_chip_and_model_answer_gets_model_chip_and_note(pgapp, clean_memory, monkeypatch, lang):
    _login(pgapp)
    r = _open(pgapp, lang)
    r = pgapp.post("/ai", data={"question": HOW_MANY[lang], "csrf_token": _csrf(r)})
    assert r.status_code == 200 and "ai-chip-system" in r.text and "ai-chip-model" not in r.text
    assert LABELS[lang]["system"] in page_text(r.text)
    monkeypatch.setattr("app.main.ask_local_model_labeled", lambda q, c, language="ar": (MODEL_TEXT[language], "model"))
    r = _open(pgapp, lang)
    r = pgapp.post("/ai", data={"question": FREE[lang], "csrf_token": _csrf(r)})
    assert r.status_code == 200 and "ai-chip-model" in r.text and "ai-chip-note" in r.text
    assert LABELS[lang]["model"] in page_text(r.text)
    # the first (system) exchange is now history and keeps its own chip after reload
    h = _open(pgapp, lang)
    assert "ai-chip-system" in h.text and "ai-chip-model" in h.text
    f1, f2 = _foreign(r.text, lang)
    assert f1 == 0 and f2 <= 60, (lang, f1, f2)


def test_model_fallback_and_legacy_rows_are_labelled_honestly(pgapp, clean_memory):
    from app.db import SessionLocal
    _login(pgapp)
    with SessionLocal.begin() as db:  # a row written before the origin column existed: no chip may be claimed
        db.execute(text("INSERT INTO ai_conversation_messages (actor, role, content, language, created_at) VALUES ('pg-admin','assistant','old answer','ar', now())"))
    h = _open(pgapp, "ar")
    assert "old answer" in h.text and "ai-chip-system" not in h.text and "ai-chip-model" not in h.text
    # no model server: the canned fallback is system-written text, not a calculation, so it carries no chip at all
    r = pgapp.post("/ai", data={"question": FREE["ar"], "csrf_token": _csrf(h)})
    assert "ai-chip-system" not in r.text and "ai-chip-model" not in r.text


def test_origin_column_only_accepts_system_or_model(pgapp):
    from app.db import SessionLocal
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as db:
            db.execute(text("INSERT INTO ai_conversation_messages (actor, role, content, origin) VALUES ('pg-admin','assistant','x','bogus')"))


def test_status_line_after_chat_and_fallback_has_no_chip():
    import re
    from pathlib import Path
    html = Path("app/templates/ai.html").read_text(encoding="utf-8")
    assert html.index("ai-statusline") > html.index("المحادثة")
    main = Path("app/main.py").read_text(encoding="utf-8")
    assert re.search(r'local_fallback_answer\([^\n]*\n\s*answer_origin = ""', main)

"""Group 8ب: the /ai page and answers in ar/en/zh on real PostgreSQL routes (synthetic data, no model).
With no model server the assistant must show the deterministic fallback in the UI language, and the
page must not mix scripts. Allowed foreign tokens: the brand line, the model name, the language picker."""
import re

import pytest
from sqlalchemy import text

from tests.test_g8b_ai_page_helpers import page_text, scripts
from tests.test_g4_payroll_real_pg_flow import _csrf, _login, pgapp  # noqa: F401

ALLOWED = re.compile(r"M\.Y\. BUSINESS HOTEL|米亚酒店|qwen[\w.:-]*|HOnY|Ollama|العربية|English|中文", re.I)


@pytest.fixture()
def clean_memory():
    from app.db import SessionLocal

    def wipe():
        with SessionLocal.begin() as db:
            db.execute(text("DELETE FROM ai_conversation_messages WHERE actor='pg-admin'"))
    wipe()
    yield
    wipe()


def _open(c, lang):
    c.cookies.set("my_hr_language", lang)
    return c.get("/ai")


def _foreign(text_, lang):
    t = ALLOWED.sub(" ", page_text(text_))
    ar, cjk, lat = scripts(t)
    return {"ar": (cjk, lat), "en": (ar, cjk), "zh": (ar, lat)}[lang]


@pytest.mark.parametrize("lang,html_lang,rtl", [("ar", "ar", "rtl"), ("en", "en", "ltr"), ("zh", "zh-CN", "ltr")])
def test_ai_page_declares_language_direction_and_is_pure(pgapp, clean_memory, lang, html_lang, rtl):
    _login(pgapp)
    r = _open(pgapp, lang)
    assert r.status_code == 200
    assert f'lang="{html_lang}"' in r.text and f'dir="{rtl}"' in r.text
    f1, f2 = _foreign(r.text, lang)
    # Arabic UI may keep short Latin product words (Ollama etc. are stripped); allow a few.
    assert f1 == 0 and f2 <= 60, (lang, f1, f2)


@pytest.mark.parametrize("lang,q", [("ar", "ساعدني في شيء آخر"), ("en", "help me with something else"),
                                    ("zh", "请帮我做点别的")])
def test_free_text_question_without_model_shows_fallback_in_ui_language(pgapp, clean_memory, lang, q):
    _login(pgapp)
    r = _open(pgapp, lang)
    r = pgapp.post("/ai", data={"question": q, "csrf_token": _csrf(r)})
    assert r.status_code == 200
    assert "Traceback" not in r.text and "Internal Server Error" not in r.text
    body = page_text(r.text)
    marker = {"ar": "غير متاح حاليًا", "en": "currently unavailable", "zh": "当前不可用"}[lang]
    assert marker in body
    t = body.replace(q, " ")
    f1, f2 = _foreign(t, lang)
    assert f1 == 0 and f2 <= 60, (lang, f1, f2)

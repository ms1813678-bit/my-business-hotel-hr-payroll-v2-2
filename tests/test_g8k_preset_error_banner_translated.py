"""Reviewer-2 purity lead: app/report_builder.py save_preset raises
"تعذر حفظ الاختيار الآن، حاول مرة أخرى." which has no EN/ZH catalog entry.

This pins the reason that is safe: the message never reaches the UI. The only
production caller (POST /reports/presets in app/main.py) catches ValueError and
redirects to /reports?error=preset, whose banner text IS catalogued and is
translated by the post-render layer. So the race message must never appear in
any rendered page, in any language.

If someone later surfaces the exception text directly, these tests fail.
"""
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main
from app.csrf import csrf_protect
from app.db import Base
from app.dependencies import get_current_admin
from app.models import AdminAccount

RACE_MESSAGE = "تعذر حفظ الاختيار الآن، حاول مرة أخرى."

BANNER = {
    "ar": "تعذر حفظ الاختيار. راجع الاسم وحاول مرة أخرى.",
    "en": "Could not save the selection. Check the name and try again.",
    "zh": "无法保存方案，请检查名称后重试。",
}

ARABIC_LETTER = re.compile(r"[\u0600-\u06FF]")

PRESET_FORM = {
    "preset_name": "G8K اختيار",
    "report_type": "advances",
    "period": "custom",
    "start_date": "2026-11-01",
    "end_date": "2026-11-30",
    "fields": ["emp_name"],
}


@pytest.fixture()
def factory(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(main, "SessionLocal", factory)
    main.app.dependency_overrides[get_current_admin] = lambda: AdminAccount(
        username="g8k-admin", active=True
    )
    main.app.dependency_overrides[csrf_protect] = lambda: None
    yield factory
    main.app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def _client(language):
    client = TestClient(main.app)
    if language != "ar":
        client.cookies.set("my_hr_language", language)
    return client


def test_race_value_error_becomes_generic_preset_redirect(factory, monkeypatch):
    """The exact race ValueError from save_preset is swallowed into ?error=preset."""
    calls = []

    def _boom(*args, **kwargs):
        calls.append(1)
        raise ValueError(RACE_MESSAGE)

    monkeypatch.setattr(main, "save_preset", _boom)
    with _client("ar") as client:
        response = client.post("/reports/presets", data=PRESET_FORM, follow_redirects=False)
    assert calls, "save_preset was never reached; the test form is wrong"
    assert response.status_code == 303
    assert response.headers["location"].startswith("/reports?error=preset")
    assert RACE_MESSAGE not in response.text


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_preset_error_banner_is_translated(factory, language):
    with _client(language) as client:
        response = client.get("/reports", params={"error": "preset"})
    assert response.status_code == 200
    assert BANNER[language] in response.text
    assert RACE_MESSAGE not in response.text


@pytest.mark.parametrize("language", ["en", "zh"])
def test_preset_error_banner_has_no_arabic(factory, language):
    with _client(language) as client:
        response = client.get("/reports", params={"error": "preset"})
    paragraph = re.search(r'<p class="error">(.*?)</p>', response.text, re.S)
    assert paragraph, "the preset error banner did not render"
    assert not ARABIC_LETTER.search(paragraph.group(1)), paragraph.group(1)


def test_race_message_absent_from_full_reports_page(factory):
    """Guard: the raw race message is not on the reports page in any language."""
    for language in ("ar", "en", "zh"):
        with _client(language) as client:
            response = client.get("/reports", params={"error": "preset"})
        assert RACE_MESSAGE not in response.text, language

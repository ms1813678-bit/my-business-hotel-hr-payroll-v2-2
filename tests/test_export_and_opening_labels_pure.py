"""Main's order (9 Dec 2026): a screen node reads purely in the language of the page.

The export buttons on the reports page and the three opening-balance labels carried Arabic and Latin in one node
(`تصدير Excel مباشر`, `سنوي A`), so the English and Chinese pages kept Arabic characters inside them. The fix is
structural: the label text is one node and the Latin code is a separate node, and the label text comes from a per-language
dict. This test reads the rendered page, not the template, so it also covers the post-render translation layer.

What it does not prove: that the rest of either page is pure, which is the runtime gate's job.
"""
import re

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main
from app.csrf import csrf_protect
from app.db import Base
from app.dependencies import ROLE_SYSTEM_ADMIN, get_current_admin
from app.models import AdminAccount

ARABIC_LETTER = re.compile(r"[\u0600-\u06FF]")

EXPORT_BUTTONS = {
    "en": ("Direct Excel export", "Monthly PDF export"),
    "zh": ("直接导出 Excel", "每月导出 PDF"),
}

OPENING_LABELS = {
    "en": ("Annual", "Weekly", "Official"),
    "zh": ("年假", "每周", "正式"),
}


@pytest.fixture()
def client_factory(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(main, "SessionLocal", factory)

    def _signed_in(request: Request):
        # The real dependency sets the restore epoch the opening screen reads, so the stand-in sets it too.
        request.state.restore_epoch = None
        request.state.admin_name = "pure-language-admin"
        return AdminAccount(id=1, username="pure-language-admin", active=True, role=ROLE_SYSTEM_ADMIN)

    main.app.dependency_overrides[get_current_admin] = _signed_in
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


@pytest.mark.parametrize("language", ["en", "zh"])
def test_report_export_buttons_are_pure_in_english_and_chinese(client_factory, language):
    with _client(language) as client:
        response = client.get("/reports")
    assert response.status_code == 200
    excel, pdf = EXPORT_BUTTONS[language]
    for label in (excel, pdf):
        assert label in response.text, label
    for node in re.findall(r"<button[^>]*>(.*?)</button>", response.text, re.S):
        assert not ARABIC_LETTER.search(node), node


@pytest.mark.parametrize("language", ["en", "zh"])
def test_opening_balance_labels_are_pure_in_english_and_chinese(client_factory, language):
    with _client(language) as client:
        response = client.get("/leave/opening")
    assert response.status_code == 200
    annual, weekly, holiday = OPENING_LABELS[language]
    for label in (annual, weekly, holiday):
        assert label in response.text, label
    # The Latin code stays Latin and sits in its own node, so it is never translated and never glued to the label.
    for code in ("A", "W", "H"):
        assert f'<span class="code">{code}</span>' in response.text, code
    for node in re.findall(r"<label>(.*?)</label>", response.text, re.S):
        assert not ARABIC_LETTER.search(node), node

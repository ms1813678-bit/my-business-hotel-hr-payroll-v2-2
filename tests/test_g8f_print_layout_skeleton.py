"""Lane F item 7: print layout skeleton and logo slot (placeholder only).

The real print logo and final printing stay held. These tests pin that the slot
exists, is EMPTY by default (no image, no real logo file referenced), is
hidden on screen and shown in print CSS, stays language-pure in ar/en/zh, and
renders an image only when a logo URL is configured. Synthetic G8F data only.
"""
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.print_layout as print_layout
from app.db import Base
from app.dependencies import get_current_admin
from app.main import app
from app.models import AdminAccount, Department, Employee

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "app" / "static" / "app.css").read_text(encoding="utf-8")
PERIOD = {"period": "custom", "start_date": "2026-11-01", "end_date": "2026-11-30"}


@pytest.fixture()
def factory(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with session_factory.begin() as db:
        dept = Department(name="G8F قسم", active=True)
        db.add(dept)
        db.flush()
        db.add(Employee(
            code="G8F-0001", full_name="موظف اختبار الطباعة G8F", department_id=dept.id,
            position="موظف", hire_date=date(2025, 1, 1), status="active",
            basic_salary=Decimal("6000"), daily_hours=Decimal("8"),
        ))
    monkeypatch.setattr("app.main.SessionLocal", session_factory)
    yield session_factory
    Base.metadata.drop_all(engine)
    engine.dispose()


def _view(language):
    app.dependency_overrides[get_current_admin] = lambda: AdminAccount(username="g8f-admin", active=True)
    try:
        with TestClient(app) as client:
            if language != "ar":
                client.cookies.set("my_hr_language", language)
            return client.get("/reports/view", params={"report_type": "payroll", "fields": ["emp_name", "emp_code"], **PERIOD})
    finally:
        app.dependency_overrides.clear()


def _header(html):
    match = re.search(r'<div class="print-header".*?</div>\s*</div>\s*</div>', html, re.S)
    assert match, "print header block missing"
    return match.group(0)


def test_logo_url_is_unset_by_default():
    assert print_layout.PRINT_LOGO_URL is None
    assert print_layout.print_logo_url() is None


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_report_page_has_header_with_empty_placeholder_slot(factory, language):
    response = _view(language)
    assert response.status_code == 200
    header = _header(response.text)
    assert "data-print-logo-slot" in header
    assert "is-placeholder" in header
    assert "<img" not in header
    # no real logo file is referenced by the slot
    assert "logo" not in header.lower().replace("print-logo-slot", "").replace("data-print-logo-slot", "")


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_header_title_is_language_pure(factory, language):
    header = _header(_view(language).text)
    text = re.sub(r"<[^>]+>", " ", header)
    arabic = re.search(r"[\u0600-\u06ff]", text)
    chinese = re.search(r"[\u4e00-\u9fff]", text)
    latin = re.search(r"[A-Za-z]", text)
    if language == "ar":
        assert arabic and not chinese and not latin
    elif language == "en":
        assert latin and not arabic and not chinese
    else:
        assert chinese and not arabic


def test_slot_renders_image_only_when_url_is_configured(factory, monkeypatch):
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", "/static/test-placeholder-logo.png")
    header = _header(_view("ar").text)
    assert '<img src="/static/test-placeholder-logo.png" alt="">' in header
    assert "is-placeholder" not in header


def test_header_is_hidden_on_screen_and_shown_in_print_css():
    assert re.search(r"^\.print-header \{ display: none; \}", CSS, re.M)
    print_blocks = re.findall(r"@media print \{(.*?)\n\}", CSS, re.S)
    assert any(".print-header { display: flex" in block and ".print-logo-slot" in block for block in print_blocks)


def test_report_title_is_not_printed_twice():
    print_blocks = re.findall(r"@media print \{(.*?)\n\}", CSS, re.S)
    assert any("body.report-print .strip h1 { display: none; }" in block and ".print-header-title" in block for block in print_blocks)

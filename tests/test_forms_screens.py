"""HR form screens (clearance 9ب, work-start receipt 9أ): validation, roles, languages, print sheets.

Synthetic data only. Runs on an in-memory SQLite database with a real login, like test_advance_routes.
The receipt wording is provisional (no owner sample yet); these tests pin the structure, not that wording.
"""
import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import forms_print
from app.db import Base, get_db
from app.forms_clearance import ClearanceReason, dummy_clearance_data
from app.forms_texts import CLEARANCE_AR_PARAGRAPHS, CLEARANCE_ZH_PARAGRAPHS
from app.main import app
from app.models import AdminAccount, AuditLog
from app.security import hash_password

PASSWORD = "Forms-Test-Password-123!"
ARABIC = re.compile(r"[؀-ۿ]")
CHINESE = re.compile(r"[一-鿿]")
GOOD = dict(date="2026-01-01", employee_name="Synthetic Employee", job_title="Test Job", national_id="00000000000000",
            reason="resignation", reason_other="", advance_deduction="100", basic_salary="5000", amount_received="4900.50")
GOOD_RECEIPT = dict(date="2026-01-01", employee_name="Synthetic Employee", job_title="Test Job",
                    national_id="00000000000000", start_date="2026-01-05")


@pytest.fixture()
def forms_client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        for name, role in (("forms-admin", "system_admin"), ("forms-finance", "finance"), ("forms-assistant", "assistant_manager")):
            db.add(AdminAccount(username=name, password_hash=hash_password(PASSWORD), active=True, role=role))
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as client:
            client.factory = factory
            yield client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def token(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def login(client, username="forms-admin"):
    page = client.get("/login")
    response = client.post("/login", data={"username": username, "password": PASSWORD, "csrf_token": token(page)},
                           follow_redirects=False)
    assert response.status_code == 303


def post(client, path, fields, csrf_value=None):
    if csrf_value is None:
        csrf_value = token(client.get("/forms/clearance"))
    return client.post(path, data={**fields, "csrf_token": csrf_value})


# ---- pure parts -------------------------------------------------------------

def _template_text():
    path = Path(__file__).resolve().parents[1] / "app" / "templates" / "forms" / "clearance.docx"
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    return "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml, re.S))


def test_fixed_wording_matches_the_clearance_template():
    text = _template_text()
    for paragraph in CLEARANCE_AR_PARAGRAPHS:
        head = re.sub(r"\{\w+\}", "", paragraph).split("{")[0][:60]
        assert head in text
    assert len(CLEARANCE_AR_PARAGRAPHS) == 5 and len(CLEARANCE_ZH_PARAGRAPHS) == 3
    for paragraph in CLEARANCE_ZH_PARAGRAPHS:
        assert paragraph[:30] in text


def test_sheets_are_arabic_front_chinese_back_with_values_filled():
    data = forms_print.parse_clearance(GOOD)
    ar, zh = forms_print.clearance_sheets(data)
    assert (ar.lang, ar.direction) == ("ar", "rtl") and (zh.lang, zh.direction) == ("zh", "ltr")
    joined_ar = " ".join(ar.paragraphs)
    joined_zh = " ".join(zh.paragraphs)
    for value in ("100", "5000", "4900.50"):
        assert value in joined_ar and value in joined_zh
    assert "{" not in joined_ar + joined_zh
    assert ("X" in [mark for _, mark, _ in ar.reasons]) and [m for _, m, _ in ar.reasons].count("X") == 1
    assert [m for _, m, _ in zh.reasons] == [m for _, m, _ in ar.reasons]
    assert not ARABIC.search(" ".join(v for _, v in zh.fields) + zh.title + joined_zh)


def test_other_reason_text_is_shown_only_when_other_is_chosen():
    data = forms_print.parse_clearance({**GOOD, "reason": "other", "reason_other": "Synthetic reason"})
    ar, _ = forms_print.clearance_sheets(data)
    assert [extra for _, _, extra in ar.reasons] == ["", "", "", "Synthetic reason"]
    data = forms_print.parse_clearance({**GOOD, "reason_other": "ignored text"})
    ar, _ = forms_print.clearance_sheets(data)
    assert [extra for _, _, extra in ar.reasons] == ["", "", "", ""]


@pytest.mark.parametrize("change", [
    dict(employee_name="a\nb"), dict(employee_name="x" * 121), dict(employee_name="  "), dict(date="2026-02-30"),
    dict(date="01/01/2026"), dict(basic_salary="-1"), dict(basic_salary="1e3"), dict(basic_salary="1.234"),
    dict(basic_salary=""), dict(amount_received="abc"), dict(advance_deduction="1,000"), dict(national_id="12 34 56"),
    dict(national_id="123"), dict(reason="nope"), dict(reason="other", reason_other=""), dict(job_title="t\u2028u"),
])
def test_bad_values_are_refused(change):
    with pytest.raises(forms_print.FormInputError):
        forms_print.parse_clearance({**GOOD, **change})


def test_empty_advance_means_zero_and_receipt_needs_start_date():
    assert forms_print.parse_clearance({**GOOD, "advance_deduction": ""}).advance_deduction == "0"
    with pytest.raises(forms_print.FormInputError):
        forms_print.parse_receipt({**GOOD_RECEIPT, "start_date": ""})


# ---- screens ---------------------------------------------------------------

def test_roles_and_csrf(forms_client):
    client = forms_client
    for path in ("/forms", "/forms/clearance", "/forms/receipt"):
        assert client.get(path, follow_redirects=False).status_code in (303, 401)
    login(client, "forms-finance")
    for path in ("/forms", "/forms/clearance", "/forms/receipt"):
        assert client.get(path).status_code == 403
    csrf_value = token(client.get("/"))
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        assert client.post(path, data={**GOOD, "csrf_token": csrf_value}).status_code == 403
    assert client.post("/forms/receipt/print", data={**GOOD_RECEIPT, "csrf_token": csrf_value}).status_code == 403
    client.cookies.clear()
    login(client, "forms-assistant")
    assert client.get("/forms/clearance").status_code == 403
    client.cookies.clear()
    login(client)
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        assert client.post(path, data=GOOD).status_code == 403  # no token
        assert client.post(path, data={**GOOD, "csrf_token": "wrong"}).status_code == 403
    assert client.get("/forms/clearance").status_code == 200


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_form_pages_show_one_language_only(forms_client, language):
    client = forms_client
    login(client)
    client.cookies.set("my_hr_language", language)
    for path in ("/forms", "/forms/clearance", "/forms/receipt"):
        page = client.get(path)
        assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
        body = re.sub(r"<(script|style)\b.*?</\1>", "", page.text, flags=re.S)
        visible = re.sub(r"<[^>]+>", " ", body)
        if language == "ar":
            assert ARABIC.search(visible) and not CHINESE.search(visible.replace("米亚酒店", ""))
        else:
            assert not ARABIC.search(visible), (language, path, ARABIC.findall(visible)[:5])
        if language == "zh":
            assert CHINESE.search(visible)
    assert "Employee clearance form" in client.get("/forms").text if language == "en" else True


@pytest.mark.parametrize("language", ["en", "zh"])
def test_error_messages_are_translated(forms_client, language):
    client = forms_client
    login(client)
    client.cookies.set("my_hr_language", language)
    cases = [dict(employee_name=""), dict(employee_name="a\nb"), dict(employee_name="x" * 121), dict(date="2026-02-30"),
             dict(date="01/01/2026"), dict(basic_salary="-1"), dict(national_id="12"), dict(reason="nope"),
             dict(reason="other", reason_other="")]
    for change in cases:
        page = post(client, "/forms/clearance/print", {**GOOD, **change})
        assert page.status_code == 200 and 'role="alert"' in page.text
        alert = re.search(r'role="alert">(.*?)</span>', page.text, re.S).group(1)
        assert not ARABIC.search(alert), (change, alert)
    page = post(client, "/forms/receipt/print", {**GOOD_RECEIPT, "start_date": ""})
    assert not ARABIC.search(re.search(r'role="alert">(.*?)</span>', page.text, re.S).group(1))


def test_error_keeps_typed_values_and_prints_nothing(forms_client):
    client = forms_client
    login(client)
    page = post(client, "/forms/clearance/print", {**GOOD, "basic_salary": "bad"})
    assert 'name="employee_name" value="Synthetic Employee"' in page.text and 'data-sheet=' not in page.text


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_print_page_is_arabic_front_chinese_back_in_every_ui_language(forms_client, language):
    client = forms_client
    login(client)
    client.cookies.set("my_hr_language", language)
    page = post(client, "/forms/clearance/print", {**GOOD, "employee_name": "<script>alert(1)</script>"})
    assert page.status_code == 200
    assert "<script>alert(1)</script>" not in page.text and "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text
    sheets = re.findall(r'<section class="sheet"[^>]*data-sheet="(\w+)"', page.text)
    assert sheets == ["ar", "zh"]
    ar_part, zh_part = page.text.split('data-sheet="zh"')
    tags = re.findall(r'<section class="sheet"[^>]*>', page.text)
    assert 'dir="rtl"' in tags[0] and 'lang="ar"' in tags[0] and 'dir="ltr"' in tags[1] and 'lang="zh"' in tags[1]
    assert all("data-no-translate" in tag for tag in tags) and not ARABIC.search(zh_part.split("</section>")[0])
    assert "نموذج اخلاء طرف موظف" in ar_part and "员工離職" in zh_part
    assert "4900.50" in ar_part and "4900.50" in zh_part
    assert "@page" in page.text and "break-after: page" in page.text and "A4" in page.text
    assert page.text.count('class="sheet"') == 2


def test_docx_download_is_a_filled_word_file(forms_client):
    client = forms_client
    login(client)
    response = post(client, "/forms/clearance/docx", {**GOOD, "employee_name": "A/B:C"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert "filename*=UTF-8''" in response.headers["content-disposition"] and "A/B" not in response.headers["content-disposition"]
    xml = zipfile.ZipFile(BytesIO(response.content)).read("word/document.xml").decode("utf-8")
    assert "{{" not in xml and "A/B:C" in xml and "4900.50" in xml
    bad = post(client, "/forms/clearance/docx", {**GOOD, "basic_salary": "x"})
    assert bad.status_code == 200 and bad.headers["content-type"].startswith("text/html")


def test_receipt_print_and_provisional_notice(forms_client):
    client = forms_client
    login(client)
    assert "مؤقت" in client.get("/forms/receipt").text
    page = post(client, "/forms/receipt/print", GOOD_RECEIPT)
    assert page.status_code == 200 and re.findall(r'data-sheet="(\w+)"', page.text) == ["ar", "zh"]
    assert page.text.count("2026-01-05") >= 2


def test_forms_store_and_change_nothing(forms_client):
    client = forms_client
    login(client)
    with client.factory() as db:
        before = db.scalar(select(func.count()).select_from(AuditLog))
    post(client, "/forms/clearance/print", GOOD)
    post(client, "/forms/clearance/docx", GOOD)
    post(client, "/forms/receipt/print", GOOD_RECEIPT)
    with client.factory() as db:
        assert db.scalar(select(func.count()).select_from(AuditLog)) == before


def test_sidebar_link_only_for_system_admin(forms_client):
    client = forms_client
    login(client)
    assert 'href="/forms"' in client.get("/forms").text
    client.cookies.clear()
    login(client, "forms-finance")
    assert 'href="/forms"' not in client.get("/reports").text

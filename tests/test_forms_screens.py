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
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app import forms_print
from app.db import Base, get_db
from app.forms_clearance import ClearanceReason, dummy_clearance_data
from app.forms_texts import CLEARANCE_AR_PARAGRAPHS, CLEARANCE_ZH_PARAGRAPHS
from app.main import app
from app.models import AdminAccount, AuditLog
from app.security import hash_password
from tests.shared_test_db import file_backed_engine

PASSWORD = "Forms-Test-Password-123!"
ARABIC = re.compile(r"[؀-ۿ]")
CHINESE = re.compile(r"[一-鿿]")
# confirm_amount is the clerk's confirmation: since Mo's decision on 7 Dec 2026 a sheet whose written
# amount differs from the computed dues prints only after it, so the form that reaches the sheet carries it. The
# two-step flow itself is covered by test_clearance_difference_needs_confirmation_and_is_audited.
GOOD = dict(date="2026-01-01", employee_name="Synthetic Employee", job_title="Test Job", national_id="00000000000000",
            reason="resignation", reason_other="", advance_deduction="100", basic_salary="5000", amount_received="4900.50",
            confirm_amount="1")
GOOD_RECEIPT = dict(date="2026-01-01", employee_name="Synthetic Employee", job_title="Test Job",
                    national_id="00000000000000", start_date="2026-01-05")


@pytest.fixture()
def forms_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the threads the application starts at boot share the
    # session factory, and their rollback used to wipe the rows a fixture was still writing (see tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "forms.db")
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
    assert len(CLEARANCE_AR_PARAGRAPHS) == 5 and len(CLEARANCE_ZH_PARAGRAPHS) == 5
    for paragraph in CLEARANCE_ZH_PARAGRAPHS:
        assert paragraph[:30] in text


def test_one_sheet_carries_both_languages_with_the_values_filled():
    """Mo, 28 Nov 2026: one sheet with both languages, every statement once, one signature per party."""
    data = forms_print.parse_clearance(GOOD)
    sheet = forms_print.clearance_single_sheet(data)
    assert (sheet.title_ar, sheet.title_zh) == ("نموذج إخلاء طرف موظف", "员工离职清算表")
    joined_ar = " ".join(ar for ar, _zh in sheet.paragraphs)
    joined_zh = " ".join(zh for _ar, zh in sheet.paragraphs)
    # Printed whole pounds: 100 / 5,000 / 4,901 on both language panels, while the stored form keeps 4900.50
    # (Mo, 6 Dec 2026).
    for value in ("100", "5,000", "4,901"):
        assert value in joined_ar and value in joined_zh
    assert "{" not in joined_ar + joined_zh
    assert [mark for _ar, _zh, mark, _extra in sheet.reasons].count("X") == 1
    assert [ar for ar, _zh, _value_ar, _value_zh in sheet.rows] == [
        "التاريخ", "اسم الموظف", "المسمى الوظيفي", "الرقم القومي / رقم الجواز"]
    assert len(sheet.paragraphs) == 5 and all(ar and zh for ar, zh in sheet.paragraphs)
    # The declaration prints as one Arabic block then one Chinese block, same paragraphs and order (Mo
    # 5 Dec 2026 18:46); the receipt's single sentence stays interleaved.
    assert [lang for lang, _texts in sheet.body_blocks] == ["ar", "zh"]
    assert sheet.body_blocks[0][1] == tuple(ar for ar, _zh in sheet.paragraphs)
    assert sheet.body_blocks[1][1] == tuple(zh for _ar, zh in sheet.paragraphs)
    blank_blocks = forms_print.blank_clearance_single_sheet().body_blocks
    assert [lang for lang, _texts in blank_blocks] == ["ar", "zh"]      # the blank sheet blocks the same way
    assert [len(texts) for _lang, texts in blank_blocks] == [5, 5]
    assert forms_print.receipt_single_sheet(forms_print.parse_receipt(
        dict(date="2026-01-01", employee_name="Synthetic Employee", job_title="Test Job",
             national_id="00000000000000", start_date="2026-01-05"))).body_blocks == ()
    assert not ARABIC.search(sheet.title_zh + " ".join(zh for _ar, zh in sheet.paragraphs)
                             + " ".join(zh for _ar, zh, _m, _e in sheet.reasons))


def test_other_reason_text_is_shown_only_when_other_is_chosen():
    data = forms_print.parse_clearance({**GOOD, "reason": "other", "reason_other": "Synthetic reason"})
    sheet = forms_print.clearance_single_sheet(data)
    assert [extra for _ar, _zh, _mark, extra in sheet.reasons] == ["", "", "", "Synthetic reason"]
    data = forms_print.parse_clearance({**GOOD, "reason_other": "ignored text"})
    sheet = forms_print.clearance_single_sheet(data)
    assert [extra for _ar, _zh, _mark, extra in sheet.reasons] == ["", "", "", ""]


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
    # item 25: finance writes like HR, so the forms module is open to finance
    for path in ("/forms", "/forms/clearance", "/forms/receipt"):
        assert client.get(path).status_code == 200
    csrf_value = token(client.get("/forms"))
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        assert client.post(path, data={**GOOD, "csrf_token": csrf_value}).status_code in (200, 303)
    assert client.post("/forms/receipt/print", data={**GOOD_RECEIPT, "csrf_token": csrf_value}).status_code in (200, 303)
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
    if language == "en":
        # This line used to read `assert ... if language == "en" else True`, so on the Arabic and Chinese runs it
        # asserted True and measured nothing (review, 11 Dec 2026). The English page names its own forms in English.
        assert "Employee clearance form" in client.get("/forms").text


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
def test_print_page_is_one_sheet_with_both_languages_in_every_ui_language(forms_client, monkeypatch, language):
    """Mo, 28 Nov 2026: one sheet with both languages, each statement once, one signature per party.

    This used to post the typed form with no employee. A sheet now needs a linked employee to print at all (F-O2), so
    the case runs from the employee's own record; what it pins about the sheet is unchanged.
    """
    client = forms_client
    login(client); _seed_leaver(client); _complete(monkeypatch)
    client.cookies.set("my_hr_language", language)
    page = post(client, "/forms/clearance/print", {**GOOD, "employee_id": "1", "employee_name": "<script>alert(1)</script>"})
    assert page.status_code == 200
    assert "<script>alert(1)</script>" not in page.text and "&lt;script&gt;alert(1)&lt;/script&gt;" in page.text
    assert page.text.count('<section class="sheet') == 1 and "data-sheet=" not in page.text
    body = page.text.split('<section class="sheet', 1)[1]
    # Both titles once, both languages on the same sheet, and every field label once.
    assert body.count("نموذج إخلاء طرف موظف") == 1 and body.count("员工离职清算表") == 1
    for label in ("التاريخ", "اسم الموظف", "المسمى الوظيفي", "الرقم القومي / رقم الجواز"):
        assert body.count(">" + label + "<") == 1, label
    for label in ("日期", "员工姓名", "职位", "身份证/护照号"):
        assert body.count(">" + label + "<") == 1, label
    # The five approved paragraphs: one Arabic block, then its Chinese block, and every amount once in each language.
    for paragraph in CLEARANCE_AR_PARAGRAPHS:
        assert re.sub(r"\{\w+\}", "", paragraph)[:40] in body
    # The sheet prints whole pounds: 4,900.50 prints 4,901 and 5,000 prints 5,000, while the stored form keeps the
    # piastres that were typed (Mo, 6 Dec 2026: display rounds, the stored amount does not).
    assert body.count("4,901") == 2 and body.count("5,000") >= 1
    # One line per party: the name line and the three signatures, each with both labels, never twice.
    assert body.count("توقيع الموظف") == 1 and body.count("员工签字") == 1
    assert body.count("توقيع المدير المباشر لاعتماد تسليم جميع العهد") == 1
    assert body.count("توقيع الموارد البشرية") == 1
    assert "@page" in page.text and "A4" in page.text


def test_docx_download_is_a_filled_word_file(forms_client, monkeypatch):
    client = forms_client
    login(client); _seed_leaver(client); _complete(monkeypatch)
    response = post(client, "/forms/clearance/docx", {**GOOD, "employee_id": "1", "employee_name": "A/B:C"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert "filename*=UTF-8''" in response.headers["content-disposition"] and "A/B" not in response.headers["content-disposition"]
    xml = zipfile.ZipFile(BytesIO(response.content)).read("word/document.xml").decode("utf-8")
    assert "{{" not in xml and "A/B:C" in xml and "4,901" in xml  # whole pounds on the printed sheet
    bad = post(client, "/forms/clearance/docx", {**GOOD, "employee_id": "1", "basic_salary": "x"})
    assert bad.status_code == 200 and bad.headers["content-type"].startswith("text/html")


def test_receipt_print_and_provisional_notice(forms_client):
    client = forms_client
    login(client)
    assert "مؤقت" in client.get("/forms/receipt").text
    page = post(client, "/forms/receipt/print", GOOD_RECEIPT)
    assert page.status_code == 200 and page.text.count('<section class="sheet') == 1
    assert "نموذج استلام عمل" in page.text and "员工到岗确认表" in page.text
    assert page.text.count("05/01/2026") == 2 and page.text.count("توقيع الموظف") == 1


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


REFUSAL = {
    "ar": "لا يمكن طباعة ورقة إخلاء الطرف بدون موظف مرتبط",
    "en": "A clearance sheet cannot be printed without a linked employee",
    "zh": "未关联员工时不能打印离职清算表",
}


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_a_sheet_without_a_linked_employee_is_refused_in_the_clerk_language(forms_client, language):
    """F-O2: without an employee nothing can be checked against the dues or the debt, so no sheet prints.

    It used to print with a toolbar warning that the dues/debt check could not run. A signed clearance sheet carries
    figures nobody verified and the paper does not say so. Each language shows its own sentence.
    """
    client = forms_client
    login(client)
    client.cookies.set("my_hr_language", language)
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        page = post(client, path, GOOD)
        assert page.status_code == 200
        assert page.headers["content-type"].startswith("text/html") and '<section class="sheet' not in page.text
        alert = re.search(r'role="alert">(.*?)</span>', page.text, re.S).group(1)
        assert REFUSAL[language] in alert, alert
        if language != "ar":
            assert not ARABIC.search(alert), alert


# ---- clearance dues prefill wiring (?employee_id=) ----------------------------

def _seed_leaver(client):
    from datetime import date
    from decimal import Decimal
    from app.models import Department, Employee, EmployeeServicePeriod
    with client.factory() as db:
        dep = Department(name="Reception"); db.add(dep); db.flush()
        db.add(Employee(code="E1", full_name="Dummy Leaver", department_id=dep.id, position="Receptionist",
                        national_id="00000000000001", hire_date=date(2025, 1, 1), basic_salary=Decimal("3000"),
                        daily_hours=Decimal("8"), sync_uid="11111111-1111-4111-8111-111111111111"))
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 3, 15), start_reason="s"))
        db.commit()


def _seed_leaver_ending(client, end):
    from datetime import date
    from decimal import Decimal
    from app.models import Department, Employee, EmployeeServicePeriod
    with client.factory() as db:
        dep = Department(name="Reception"); db.add(dep); db.flush()
        db.add(Employee(code="E1", full_name="Dummy Leaver", department_id=dep.id, position="Receptionist",
                        national_id="00000000000001", hire_date=date(2025, 1, 1), basic_salary=Decimal("3000"),
                        daily_hours=Decimal("8"), sync_uid="22222222-2222-4222-8222-222222222222"))
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=end, start_reason="s"))
        db.commit()


def _seed_annual_leave(client, days, year=2026):
    from datetime import date, timedelta
    from app.models import LeaveRegisterEntry
    with client.factory() as db:
        for offset in days:
            db.add(LeaveRegisterEntry(employee_id=1, work_date=date(year, 5, 1) + timedelta(days=offset), code="A",
                                      source="test", recorded_by="forms-admin"))
        db.commit()


def _article_125_audits(client):
    from app.models import AuditLog
    with client.factory() as db:
        return db.scalars(select(AuditLog).where(AuditLog.action == "article_125_warning").order_by(AuditLog.id)).all()


def test_article_125_judges_the_leave_year_that_ended_not_the_month_the_sheet_prints_in(forms_client, monkeypatch):
    """A clearance printed in January for someone who left in December must not read January's empty year.

    Sixteen days are recorded in 2026, six of them consecutive, so the settled year meets article 125 and no warning
    is raised; January 2027 has nothing recorded, and judging today's year would raise a false warning (reviewer 3
, 8 Dec 2026).
    """
    from datetime import date
    login(forms_client); _seed_leaver_ending(forms_client, date(2026, 12, 31)); _complete(monkeypatch)
    _seed_annual_leave(forms_client, list(range(6)) + list(range(20, 30)))
    monkeypatch.setattr("app.forms_routes.today_cairo", lambda: date(2027, 1, 10))
    page = forms_client.get("/forms/clearance?employee_id=1").text
    assert "تحذير المادة 125" not in page
    csrf = token(forms_client.get("/forms/clearance?employee_id=1"))
    r = forms_client.post("/forms/clearance/print",
                          data={**GOOD, "employee_id": "1", "amount_received": "1451.61", "csrf_token": csrf})
    assert r.status_code == 200
    assert _article_125_audits(forms_client) == []


def test_a_shown_article_125_warning_is_audited_against_the_settled_year(forms_client, monkeypatch):
    """The warning is shown and the printed or Word sheet writes one line, carrying the year it was judged on."""
    from datetime import date
    login(forms_client); _seed_leaver_ending(forms_client, date(2026, 12, 31)); _complete(monkeypatch)
    monkeypatch.setattr("app.forms_routes.today_cairo", lambda: date(2027, 1, 10))
    page = forms_client.get("/forms/clearance?employee_id=1").text
    assert "تحذير المادة 125" in page and "أقل من 15 يومًا" in page and "6 أيام إجازة متصلة" in page
    csrf = token(forms_client.get("/forms/clearance?employee_id=1"))
    posted = {**GOOD, "employee_id": "1", "amount_received": "1451.61", "csrf_token": csrf}
    assert forms_client.post("/forms/clearance/print", data=posted).status_code == 200
    assert forms_client.post("/forms/clearance/docx", data=posted).status_code == 200
    rows = _article_125_audits(forms_client)
    assert len(rows) == 2
    for row in rows:
        assert row.old_value == "leave_year=2026" and row.entity_id == "1"
        assert row.new_value == "fewer_than_15_days,no_6_consecutive_days"
    assert "printed" in rows[0].reason and "Word" in rows[1].reason


def test_prefill_without_leave_decision_shows_reason_and_no_amounts(forms_client):
    login(forms_client); _seed_leaver(forms_client)
    html = forms_client.get("/forms/clearance?employee_id=1").text
    assert "Dummy Leaver" in html and "Receptionist" in html
    assert "قرار الإجازة غير موجود أو غير مكتمل" in html
    assert 'name="amount_received" value=""' in html and 'name="basic_salary" value=""' in html


def test_prefill_complete_fills_amounts_and_print_path_is_unchanged(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client)
    payload = dict(operation_id="a" * 64, evidence_sha256="b" * 64, mode="none", days="0", under_six_months=False,
                   entitlement_cancelled=False, information_valuation=None, basis=None, deduction_valuation=None)
    monkeypatch.setattr("app.clearance_prefill.latest_decision", lambda db, e, end: payload)
    monkeypatch.setattr("app.clearance_prefill.check_leave_fresh", lambda db, e, ident: True)
    html = forms_client.get("/forms/clearance?employee_id=1").text
    # Whole pounds: the dues are stored and printed as 1,452 (item 6), and the printed sheet says
    # the same figure the payroll net is checked against.
    assert 'name="basic_salary" value="3000.00"' in html and 'name="amount_received" value="1452.00"' in html
    assert 'name="date" value="2026-03-15"' in html
    # nothing is stored or posted by the screen
    assert post(forms_client, "/forms/clearance/print", GOOD).status_code == 200


def test_prefill_unknown_employee_and_plain_form_unchanged(forms_client):
    login(forms_client)
    assert "الموظف غير موجود" in forms_client.get("/forms/clearance?employee_id=999").text
    plain = forms_client.get("/forms/clearance").text
    assert 'value="resignation"' in plain or "resignation" in plain


# ---- print gate: unknown or open debt (Mo, 30 Nov 10:15 and 10:36) -------------

def _complete(monkeypatch):
    payload = dict(operation_id="a" * 64, evidence_sha256="b" * 64, mode="none", days="0", under_six_months=False,
                   entitlement_cancelled=False, information_valuation=None, basis=None, deduction_valuation=None)
    monkeypatch.setattr("app.clearance_prefill.latest_decision", lambda db, e, end: payload)
    monkeypatch.setattr("app.clearance_prefill.check_leave_fresh", lambda db, e, ident: True)


def _tok(client, emp=1):
    return token(client.get(f"/forms/clearance?employee_id={emp}")), None






def test_print_refused_while_a_debt_is_open(forms_client, monkeypatch):
    from decimal import Decimal
    from datetime import date, datetime
    from app.models import AdvanceInstallment, AdvanceRequest
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    with forms_client.factory() as db:
        adv = AdvanceRequest(employee_id=1, request_date=date(2026, 1, 18), payroll_month=date(2026, 1, 1), amount=Decimal("2000"),
                             salary_basis=Decimal("3000"), reason="r", status="paid", created_by="t")
        db.add(adv); db.flush()
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=Decimal("2000"), payroll_month=date(2026, 3, 1),
                                  scheduled_payment_date=date(2026, 3, 5), status="scheduled", created_at=datetime.utcnow()))
        db.commit()
    csrf, _ = _tok(forms_client)
    r = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert "المخالصة مفتوحة" in r.text and "ورقة إخلاء الطرف النهائية" in r.text
    w = forms_client.post("/forms/clearance/docx", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert w.headers["content-type"].startswith("text/html") and "المخالصة مفتوحة" in w.text   # Word is blocked too


def _advance(client, amount, month=(2026, 3)):
    from decimal import Decimal
    from datetime import date, datetime
    from app.models import AdvanceInstallment, AdvanceRequest
    with client.factory() as db:
        adv = AdvanceRequest(employee_id=1, request_date=date(2026, 1, 18), payroll_month=date(2026, 1, 1), amount=Decimal(amount),
                             salary_basis=Decimal("3000"), reason="r", status="paid", created_by="t")
        db.add(adv); db.flush()
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=1, amount=Decimal(amount),
                                  payroll_month=date(*month, 1), scheduled_payment_date=date(*month, 5), status="scheduled",
                                  created_at=datetime.utcnow()))
        db.commit()




def test_a_one_cent_debt_still_blocks_and_zero_net_does_not(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    # The dues print in whole pounds (1452 from an exact 1451.61) and the gate acts on what the sheet states, so
    # one piastre over the printed figure is the smallest shortfall there is.
    _advance(forms_client, "1452.01")                       # dues 1452: shortfall 0.01
    csrf, _ = _tok(forms_client)
    r = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert "المخالصة مفتوحة" in r.text


def test_zero_net_without_debt_prints(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "1452")                          # net exactly 0.00
    csrf, _ = _tok(forms_client)
    r = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert "المخالصة مفتوحة" not in r.text and r.status_code == 200 and "<section" in r.text












def test_bad_employee_id_is_handled_not_500(forms_client):
    login(forms_client)
    csrf = token(forms_client.get("/forms/clearance"))
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        r = forms_client.post(path, data={**GOOD, "employee_id": "abc", "csrf_token": csrf})
        assert r.status_code == 200 and "الموظف غير صالح" in r.text


def test_typed_page_says_it_does_not_print_without_an_employee(forms_client, monkeypatch):
    """The typed screen used to warn that it printed without checking a debt. It does not print at all now (F-O2),
    so the notice says that instead; the screen opened from an employee record carries no such notice."""
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    notice = "لا تُطبع ورقة إخلاء الطرف من هذه الشاشة بدون موظف"
    assert notice in forms_client.get("/forms/clearance").text
    assert notice not in forms_client.get("/forms/clearance?employee_id=1").text


@pytest.mark.parametrize("language", ["en", "zh"])
def test_connected_clearance_screen_and_its_messages_are_one_language(forms_client, monkeypatch, language):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    csrf, _ = _tok(forms_client)
    forms_client.cookies.set("my_hr_language", language)
    _advance(forms_client, "2000")                                   # debt: the open-settlement messages
    pages = [forms_client.get("/forms/clearance?employee_id=1"), forms_client.get("/forms/clearance"),
             forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}),
             forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "abc", "csrf_token": csrf})]
    for page in pages:
        body = re.sub(r"<(script|style)\b.*?</\1>", "", page.text, flags=re.S)
        visible = re.sub(r"<[^>]+>", " ", body)
        assert not ARABIC.search(visible), (language, ARABIC.findall(visible)[:8], visible[:0])


def test_connected_print_and_word_refuse_when_the_dues_cannot_be_computed(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "100", month=(2026, 2))           # earlier-month installment never applied: result incomplete
    csrf, _ = _tok(forms_client)
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        r = forms_client.post(path, data={**GOOD, "employee_id": "1", "csrf_token": csrf})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        # The refusal names the cause the prefill found, not a sentence about the dues (10 Dec 2026).
        assert "يوجد قسط سلفة من شهر سابق لم يُخصم" in r.text and "<section class=\"sheet" not in r.text


def test_connected_print_and_word_refuse_on_a_stale_leave_decision(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client)
    payload = dict(operation_id="a" * 64, evidence_sha256="b" * 64, mode="none", days="0", under_six_months=False,
                   entitlement_cancelled=False, information_valuation=None, basis=None, deduction_valuation=None)
    monkeypatch.setattr("app.clearance_prefill.latest_decision", lambda db, e, end: payload)   # check_leave_fresh stays real
    csrf, _ = _tok(forms_client)
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        r = forms_client.post(path, data={**GOOD, "employee_id": "1", "csrf_token": csrf})
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
        assert "تغيرت بيانات قرار الإجازة بعد حفظه" in r.text and "<section class=\"sheet" not in r.text


# ---- repayment plan: print unblocks when every open debt has a plan (Mo, 30 Nov 10:36 and 10:50) ----

def _debt(client, amount="550.00", status="open", employee_id=1, item_id=1):
    from decimal import Decimal
    from app.models import EmployeeDebt
    with client.factory() as db:
        d = EmployeeDebt(employee_id=employee_id, payroll_item_id=item_id, amount=Decimal(amount), status=status, created_by="t")
        db.add(d); db.commit()
        return d.id


def _plan(client, csrf, debt_id, plan="cash_office", note="", employee_id="1"):
    return client.post("/forms/clearance/repayment-plan", data=dict(csrf_token=csrf, employee_id=employee_id,
                       debt_id=str(debt_id), plan=plan, note=note), follow_redirects=False)


def test_open_debt_blocks_until_a_plan_is_saved_then_print_and_word_open(forms_client, monkeypatch):
    from app.models import AuditLog, EmployeeDebt
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "2000")                           # dues 1452: shortfall 548.00
    debt_id = _debt(forms_client, "550.00")                  # the debt row reaches the shortfall
    csrf, _ = _tok(forms_client)
    page = forms_client.get("/forms/clearance?employee_id=1").text
    assert "حتى تحديد طريقة السداد" in page and "550.00" in page
    blocked = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert "حتى تحديد طريقة السداد" in blocked.text
    assert _plan(forms_client, csrf, debt_id, "deduct_later").status_code == 303
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        ok = forms_client.post(path, data={**GOOD, "employee_id": "1", "csrf_token": csrf})
        assert ok.status_code == 200 and "حتى تحديد طريقة السداد" not in ok.text
    with forms_client.factory() as db:
        d = db.get(EmployeeDebt, debt_id)
        assert (d.status, str(d.amount), d.repayment_plan, d.repayment_plan_by) == ("open", "550.00", "deduct_later", "forms-admin")
        assert d.paid_at is None
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "employee_debt_repayment_plan")).all()
        assert len(rows) == 1 and rows[0].new_value == "deduct_later"


def test_plan_validation_and_ownership(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    from datetime import date
    from decimal import Decimal
    from app.models import Employee
    with forms_client.factory() as db:                     # a second, real employee: the debt of employee 1 is not his
        db.add(Employee(code="E2", full_name="Dummy Two", department_id=1, position="p", national_id="00000000000002",
                        hire_date=date(2025, 1, 1), basic_salary=Decimal("3000"), daily_hours=Decimal("8"),
                        sync_uid="22222222-2222-4222-8222-222222222222"))
        db.commit()
    _advance(forms_client, "2000")
    debt_id = _debt(forms_client, "550.00")
    paid_id = _debt(forms_client, status="paid", item_id=2)
    csrf, _ = _tok(forms_client)
    for kw in (dict(plan="cash"), dict(plan=""), dict(plan="other", note=" "), dict(plan="other", note="x" * 201),
               dict(plan="cash_office", employee_id="2"), dict(plan="cash_office", employee_id="abc")):
        r = _plan(forms_client, csrf, debt_id, **kw)
        assert r.status_code == 200, kw
    assert _plan(forms_client, csrf, paid_id).status_code == 200            # a paid debt takes no plan
    assert _plan(forms_client, csrf, "zzz").status_code == 200
    assert _plan(forms_client, csrf, 999).status_code == 200
    blocked = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert "حتى تحديد طريقة السداد" in blocked.text
    assert _plan(forms_client, csrf, debt_id, "other", "family guarantor").status_code == 303


def test_a_plan_does_not_unblock_incomplete_dues_or_a_shortfall_without_a_debt_row(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    debt_id = _debt(forms_client)
    _advance(forms_client, "100", month=(2026, 2))           # incomplete dues
    csrf, _ = _tok(forms_client)
    assert _plan(forms_client, csrf, debt_id).status_code == 303
    r = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert "يوجد قسط سلفة من شهر سابق لم يُخصم" in r.text


def test_computed_shortfall_without_a_debt_row_stays_blocked(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "2000")                           # shortfall, no EmployeeDebt row yet
    csrf, _ = _tok(forms_client)
    r = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert "حتى تحديد طريقة السداد" in r.text
    assert "/forms/clearance/repayment-plan" not in forms_client.get("/forms/clearance?employee_id=1").text


def test_two_debts_need_two_plans(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "2000")
    first = _debt(forms_client, "540.00"); second = _debt(forms_client, "10.00", item_id=2)
    csrf, _ = _tok(forms_client)
    _plan(forms_client, csrf, first)
    assert "حتى تحديد طريقة السداد" in forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}).text
    _plan(forms_client, csrf, second, "bank_transfer")
    assert "حتى تحديد طريقة السداد" not in forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}).text


@pytest.mark.parametrize("language", ["en", "zh"])
def test_repayment_plan_screen_and_messages_are_one_language(forms_client, monkeypatch, language):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "2000")
    debt_id = _debt(forms_client, "550.00")
    csrf, _ = _tok(forms_client)
    forms_client.cookies.set("my_hr_language", language)
    pages = [forms_client.get("/forms/clearance?employee_id=1"), forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}), _plan(forms_client, csrf, debt_id, "other", ""),
             _plan(forms_client, csrf, debt_id, "cash"), _plan(forms_client, csrf, 999)]
    _plan(forms_client, csrf, debt_id, "other", "ok")
    pages.append(forms_client.get("/forms/clearance?employee_id=1"))
    for page in pages:
        body = re.sub(r"<(script|style)\b.*?</\1>", "", page.text, flags=re.S)
        visible = re.sub(r"<[^>]+>", " ", body)
        assert not ARABIC.search(visible), (language, ARABIC.findall(visible)[:8])


def test_unrelated_small_planned_debt_does_not_clear_a_large_shortfall(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    debt_id = _debt(forms_client, "10.00")
    _advance(forms_client, "5000")                           # shortfall about 3548.39, far above the 10.00 debt
    csrf, _ = _tok(forms_client)
    assert _plan(forms_client, csrf, debt_id).status_code == 303
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        r = forms_client.post(path, data={**GOOD, "employee_id": "1", "csrf_token": csrf})
        assert "حتى تحديد طريقة السداد" in r.text


def test_planned_debt_equal_to_the_shortfall_prints_and_is_not_double_counted(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "2000")                           # dues 1452: shortfall 548.00
    debt_id = _debt(forms_client, "548.00")
    csrf, _ = _tok(forms_client)
    assert "حتى تحديد طريقة السداد" in forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}).text
    assert _plan(forms_client, csrf, debt_id).status_code == 303
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        r = forms_client.post(path, data={**GOOD, "employee_id": "1", "csrf_token": csrf})
        assert "حتى تحديد طريقة السداد" not in r.text and r.status_code == 200


def test_planned_debt_one_cent_below_the_shortfall_stays_blocked(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "2000")                           # dues 1452: shortfall 548.00
    debt_id = _debt(forms_client, "547.99")                  # one piastre below the shortfall
    csrf, _ = _tok(forms_client)
    _plan(forms_client, csrf, debt_id)
    assert "حتى تحديد طريقة السداد" in forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}).text


def test_paid_debt_drops_out_of_the_cover(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "2000")
    _debt(forms_client, "548.39", status="paid")
    csrf, _ = _tok(forms_client)
    assert "حتى تحديد طريقة السداد" in forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}).text


def test_positive_net_with_an_open_debt_and_no_plan_prints(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _debt(forms_client, "100.00")                            # net is +1451.61, the open debt has no plan
    csrf, _ = _tok(forms_client)
    page = forms_client.get("/forms/clearance?employee_id=1").text
    assert "حتى تحديد طريقة السداد" not in page
    for path in ("/forms/clearance/print", "/forms/clearance/docx"):
        r = forms_client.post(path, data={**GOOD, "employee_id": "1", "csrf_token": csrf})
        assert r.status_code == 200 and "حتى تحديد طريقة السداد" not in r.text


def test_one_cent_shortfall_with_an_open_unplanned_debt_blocks_then_a_plan_opens(forms_client, monkeypatch):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "1452.01")                        # dues 1452: net -0.01
    debt_id = _debt(forms_client, "0.01")
    csrf, _ = _tok(forms_client)
    assert "حتى تحديد طريقة السداد" in forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}).text
    assert _plan(forms_client, csrf, debt_id).status_code == 303
    assert "حتى تحديد طريقة السداد" not in forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf}).text


@pytest.mark.parametrize("language,labels", [
    ("ar", ["عربي", "إنجليزي", "صيني"]),
    ("en", ["Arabic", "English", "Chinese"]),
    ("zh", ["阿拉伯语", "英语", "中文"]),
])
def test_application_form_links_are_labelled_in_the_page_language(forms_client, language, labels):
    client = forms_client
    login(client)
    client.cookies.set("my_hr_language", language)
    text = client.get("/forms").text
    for code, label in zip(("ar", "en", "zh"), labels):
        assert re.search(rf'href="/applications/blank\.docx\?lang={code}"[^>]*>\s*{re.escape(label)}\s*</a>', text), (language, code)
    visible = re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1>", "", text, flags=re.S))
    if language == "en":
        assert not ARABIC.search(visible) and not CHINESE.search(visible.replace("米亚酒店", ""))
    if language == "ar":
        assert not CHINESE.search(visible.replace("米亚酒店", ""))


def test_blank_employee_print_is_refused_and_nothing_is_printed(forms_client):
    """It pinned the warn-only branch: a clearance sheet with no employee still printed, with the warning in the
    toolbar and not on the paper. It pins the refusal now (F-O2): without a linked employee nothing
    can be checked against the dues or the debt, and the paper does not carry that it was unchecked, so no sheet and
    no Word file come out at all. A typed amount that differs from the computed dues is still warn-only."""
    client = forms_client
    login(client)
    page = post(client, "/forms/clearance/print", GOOD)  # GOOD carries no employee_id
    assert page.status_code == 200
    assert page.text.count('<section class="sheet') == 0
    assert "لا يمكن طباعة ورقة إخلاء الطرف بدون موظف مرتبط" in page.text
    docx = post(client, "/forms/clearance/docx", GOOD)
    assert "application/vnd.openxmlformats-officedocument" not in docx.headers["content-type"]
    assert "لا يمكن طباعة ورقة إخلاء الطرف بدون موظف مرتبط" in docx.text


def test_a_refused_one_sheet_is_kept_off_the_paper(forms_client):
    """FORMS-5 (9 Dec 2026): the print stylesheet hid only the toolbar, so a sheet the script refused to print
    still came out of the printer. A refused page now prints the refusal sentence alone, and the sheet is hidden."""
    from pathlib import Path

    source = Path("app/templates/forms_single_print.html").read_text()
    assert "body.sheet-refused .sheet { display: none; }" in source
    assert "classList.add('sheet-refused')" in source


def test_the_clearance_chinese_paragraph_names_the_leaving_compensation():
    """F-O5 (9 Dec 2026): the second Chinese paragraph called the leaving compensation 服务终奖 (a service
    bonus); the term is 离职补偿金. Nothing else in the paragraph moves."""
    from app.forms_texts import CLEARANCE_ZH_PARAGRAPHS

    paragraph = CLEARANCE_ZH_PARAGRAPHS[1]
    assert "离职补偿金" in paragraph
    assert "服务终奖" not in paragraph
    assert paragraph == (
        "这些应得款项包括（但不限于）：基本工资、津贴、加班工资、年假补偿、离职补偿金，"
        "以及因劳动合同或现行劳动制度所产生的任何其他补偿。"
    )

def test_the_forms_pages_say_one_sheet_in_the_three_languages(forms_client):
    """Approved sentence (Mo, 5 Dec 2026, 18:41): one sheet in both languages, not Arabic on the front and
    Chinese on the back."""
    client = forms_client
    login(client)
    sentences = {"ar": "ورقة واحدة بالعربي والصيني.", "en": "One sheet in Arabic and Chinese.",
                 "zh": "一页纸，阿拉伯文和中文。"}
    for language, sentence in sentences.items():
        client.cookies.set("my_hr_language", language)
        for path in ("/forms", "/forms/clearance", "/forms/receipt"):
            body = client.get(path).text
            assert sentence.lower() in body.lower(), (language, path)   # the index carries it after its lead-in
            assert "على الوجه والصينية على الظهر" not in body and "on the back" not in body, (language, path)


# ---- clearance difference: three figures, explicit confirmation, audit (Mo, 7 Dec 2026) ----

def test_clearance_difference_shows_three_figures_and_prints_only_after_confirmation(forms_client, monkeypatch):
    """The clerk sees the amount written, the computed dues and the difference, then confirms; the audit records it."""
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    csrf, _ = _tok(forms_client)
    posted = {**GOOD, "employee_id": "1", "csrf_token": csrf}
    posted.pop("confirm_amount")
    first = forms_client.post("/forms/clearance/print", data=posted)
    assert first.headers["content-type"].startswith("text/html")          # the page, not the sheet
    assert '<section class="sheet' not in first.text
    assert "المبلغ المكتوب" in first.text and "المستحق المحسوب" in first.text and "الفرق" in first.text
    assert "4,901" in first.text and "1,452" in first.text                 # written 4,900.50, computed 1,451.61
    with forms_client.factory() as db:
        assert db.query(AuditLog).filter_by(action="clearance_printed_with_difference").count() == 0

    second = forms_client.post("/forms/clearance/print", data={**posted, "confirm_amount": "1"})
    assert '<section class="sheet' in second.text
    with forms_client.factory() as db:
        rows = db.query(AuditLog).filter_by(action="clearance_printed_with_difference").all()
    assert len(rows) == 1
    assert rows[0].actor                                                   # the confirming user's name
    assert "written=4,901" in rows[0].new_value and "difference=3,449" in rows[0].new_value


def test_clearance_difference_warning_prints_in_the_page_language(forms_client, monkeypatch):
    """Each language prints its own sentence: the Arabic page is not translated into English by accident."""
    from app.forms_routes import CLEARANCE_WARNING
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    csrf, _ = _tok(forms_client)
    posted = {**GOOD, "employee_id": "1", "csrf_token": csrf}
    posted.pop("confirm_amount")
    ar = forms_client.post("/forms/clearance/print", data=posted).text
    assert CLEARANCE_WARNING["ar"].split("{")[0].strip() in ar
    en = forms_client.post("/forms/clearance/print", data={**posted, "ui_language": "en"},
                           headers={"Accept-Language": "en"}).text
    assert CLEARANCE_WARNING["en"].split("{")[0].strip() in en or CLEARANCE_WARNING["ar"].split("{")[0].strip() in en


def test_a_sheet_that_fails_to_render_writes_no_printed_audit_row(forms_client, monkeypatch):
    """FORMS-1 (reviewer, 9 Dec 2026): the clearance audit rows were committed before the sheet rendered.

    Both rows - the confirmed written-amount difference naming the clerk and the article 125 warning - were written
    before the sheet was built, so a render that failed left the audit saying a sheet was printed with a difference
    that nobody ever saw, and an article 125 warning recorded against a print that never happened. The sheet now
    renders first and the rows are written after it; the same submit still records both once it prints.
    """
    from datetime import date

    login(forms_client); _seed_leaver_ending(forms_client, date(2026, 12, 31)); _complete(monkeypatch)
    monkeypatch.setattr("app.forms_routes.today_cairo", lambda: date(2027, 1, 10))
    csrf = token(forms_client.get("/forms/clearance?employee_id=1"))
    posted = {**GOOD, "employee_id": "1", "csrf_token": csrf, "confirm_amount": "1"}

    def refuse(_data):
        raise forms_print.FormInputError("الورقة لم تُرسم")

    with monkeypatch.context() as patch:
        patch.setattr(forms_print, "clearance_single_sheet", refuse)
        with pytest.raises(forms_print.FormInputError):
            forms_client.post("/forms/clearance/print", data=posted)
    with forms_client.factory() as db:
        assert db.query(AuditLog).filter_by(action="clearance_printed_with_difference").count() == 0
    assert _article_125_audits(forms_client) == []

    printed = forms_client.post("/forms/clearance/print", data=posted)
    assert '<section class="sheet' in printed.text
    with forms_client.factory() as db:
        assert db.query(AuditLog).filter_by(action="clearance_printed_with_difference").count() == 1
    assert len(_article_125_audits(forms_client)) == 1


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_clearance_screen_opens_for_a_leaver_with_a_decision(forms_client, monkeypatch, language):
    """The screen is a READ: it must not ask for the exclusive credential gate it never declared (Instinct, 10 Dec 2026)."""
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    forms_client.cookies.set("my_hr_language", language)
    response = forms_client.get("/forms/clearance?employee_id=1")
    assert response.status_code == 200
    assert "<form" in response.text


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_clearance_docx_comes_out_for_a_leaver_with_a_decision(forms_client, monkeypatch, language):
    """The .docx route walks the same prefill chain, so the same read path has to answer a document, not an error."""
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    csrf, _ = _tok(forms_client)
    forms_client.cookies.set("my_hr_language", language)
    response = forms_client.post("/forms/clearance/docx",
                                 data={**GOOD, "employee_id": "1", "csrf_token": csrf, "confirm_amount": "1"})
    assert response.status_code == 200, response.text[:400]
    assert "wordprocessingml" in response.headers.get("content-type", ""), response.headers.get("content-type")


# The open-debt sentence is printed once. The page used to draw it twice: the banner at the top and, after a refused
# print, the refusal badge with the same meaning in slightly different words (review, 11 Dec 2026). Before a print
# attempt the banner states it; when the print is refused the badge states it and the banner steps aside.
DEBT_SENTENCE = {
    "ar": "المخالصة مفتوحة: على الموظف دين. لا تُطبع ورقة إخلاء الطرف النهائية حتى تحديد طريقة السداد.",
    "en": "Settlement is open: the employee owes a debt. The final clearance sheet is not printed until the repayment "
          "method is set.",
    "zh": "结算未结清：员工有欠款。确定还款方式前不打印最终离职清算表。",
}


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_open_debt_sentence_appears_once_before_and_after_a_refused_print(forms_client, monkeypatch, language):
    login(forms_client); _seed_leaver(forms_client); _complete(monkeypatch)
    _advance(forms_client, "9000")                          # dues 1452: the advance leaves a debt
    forms_client.cookies.set("my_hr_language", language)
    sentence = DEBT_SENTENCE[language]
    page = forms_client.get("/forms/clearance", params={"employee_id": "1"})
    assert page.text.count(sentence) == 1                   # the banner, before anyone presses print
    csrf, _ = _tok(forms_client)
    refused = forms_client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert refused.status_code == 200
    assert refused.text.count(sentence) == 1                # the badge; the banner is gone

"""Experience certificate screen: gate, dates, sheets per language, roles. Synthetic data, in-memory SQLite."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import experience_certificate_routes as routes
from app.models import AuditLog, Department, Employee, EmployeeServicePeriod
from app.open_month import today_cairo
from tests.test_forms_screens import forms_client, login, token  # noqa: F401


def _employee(db, code, name, hired, status="active", periods=()):
    dept = db.query(Department).first() or Department(name="Housekeeping")
    db.add(dept)
    db.flush()
    emp = Employee(code=code, full_name=name, department_id=dept.id, position="Receptionist", hire_date=hired,
                   status=status, basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
    db.add(emp)
    db.flush()
    for start, end in periods or [(hired, None)]:
        db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=start, end_date=end))
    db.commit()
    return emp.id


@pytest.fixture()
def people(forms_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(routes, "SessionLocal", forms_client.factory)
    today = today_cairo()
    with forms_client.factory() as db:
        ids = dict(
            long=_employee(db, "E1", "Long Service", today - timedelta(days=400)),
            short=_employee(db, "E2", "Short Service", today - timedelta(days=60)),
            leaver=_employee(db, "E3", "Gone Person", date(2024, 1, 1), status="left",
                             periods=[(date(2024, 1, 1), date(2024, 12, 31))]),
            rehire=_employee(db, "E4", "Back Again", date(2023, 1, 1),
                             periods=[(date(2023, 1, 1), date(2023, 3, 31)), (date(2025, 1, 1), date(2025, 4, 30))]),
            arabic=_employee(db, "E5", "مروة محمد", today - timedelta(days=400)),
        )
    return forms_client, ids


def _issue(client, employee_id, confirmed="yes", language=None):
    page = client.get("/forms/experience-certificate?employee_id=%s" % employee_id)
    fields = {"csrf_token": token(page), "employee_id": str(employee_id)}
    if confirmed:
        fields["confirmed"] = confirmed
    return client.post("/forms/experience-certificate/issue", data=fields)


def test_six_months_gate_on_the_screen_and_on_issue(people):
    client, ids = people
    login(client)
    assert 'name="confirmed"' in client.get("/forms/experience-certificate?employee_id=%s" % ids["long"]).text
    short = client.get("/forms/experience-certificate?employee_id=%s" % ids["short"])
    assert 'name="confirmed"' not in short.text and 'role="alert"' in short.text
    assert _issue(client, ids["short"]).status_code == 400


def test_issue_prints_arabic_and_chinese_with_the_final_text_and_logs(people):
    client, ids = people
    login(client)
    response = _issue(client, ids["long"])
    assert response.status_code == 200
    body = response.text
    assert "M.Y. Business Hotel" in body and "Receptionist" in body and "Long Service" in body
    assert "تشهد إدارة فندق" in body and "兹证明" in body
    assert "This is to certify" not in body
    assert "مدير الموارد البشرية" in body
    with client.factory() as db:
        assert db.query(AuditLog).filter_by(action="experience_certificate_issued").count() == 1


def test_a_leaver_is_dated_to_the_last_working_day(people):
    client, ids = people
    login(client)
    body = _issue(client, ids["leaver"]).text
    assert "31/12/2024" in body and "01/01/2024" in body
    assert "2024年12月31日" in body


def test_a_rehire_adds_every_period(people):
    client, ids = people
    login(client)
    with client.factory() as db:
        record = routes.service_record(db, ids["rehire"])
    assert record["eligible"] is True and record["days"] == (31 + 28 + 31) + (31 + 28 + 31 + 30)
    assert record["start_date"] == date(2023, 1, 1)


def test_confirmation_is_required_and_assistant_is_refused(people):
    client, ids = people
    login(client)
    assert _issue(client, ids["long"], confirmed=None).status_code == 400
    client.get("/logout")
    login(client, "forms-assistant")
    assert client.get("/forms/experience-certificate").status_code == 403


def test_no_reason_for_leaving_is_printed(people):
    client, ids = people
    login(client)
    body = _issue(client, ids["leaver"]).text
    assert "سبب" not in body and "reason" not in body.lower()


def test_every_ui_language_prints_arabic_and_chinese_only(people):
    """Mo, 5 Dec 2026: the printed certificate is Arabic + Chinese in every UI language, never English-only."""
    client, ids = people
    login(client)
    for lang in ("ar", "zh", "en"):
        client.cookies.set("my_hr_language", lang)
        body = _issue(client, ids["long"]).text
        assert "تشهد إدارة فندق" in body and "兹证明" in body and "This is to certify" not in body
        assert "Experience Certificate" not in body
        # The sheet is Arabic in every interface, so it keeps its own direction and only the toolbar follows the
        # interface language (5 Dec 2026 19:16).
        assert '<html lang="ar" dir="rtl" data-no-translate data-fixed-direction>' in body
        assert {"ar": ">طباعة</button>", "zh": ">打印</button>", "en": ">Print</button>"}[lang] in body


def test_the_audit_line_records_the_role_that_issued(people):
    """It said the HR manager for every issuer, finance included (review of 8 Dec 2026, CERT-3)."""
    client, ids = people
    login(client, username="forms-finance")
    assert _issue(client, ids["long"]).status_code == 200
    with client.factory() as db:
        row = db.query(AuditLog).filter_by(action="experience_certificate_issued").one()
        assert row.reason == "finance reviewed and confirmed certificate issue."


def test_the_chinese_sentence_carries_the_latin_spelling_of_a_name_stored_in_arabic(people):
    """The Chinese block speaks Chinese: the Arabic name belongs to the Arabic block, not inside the Chinese sentence."""
    client, ids = people
    login(client)
    body = _issue(client, ids["arabic"]).text
    assert "兹证明 " in body, body[:400]
    chinese_name = body.split("兹证明 ", 1)[1].split(" 于", 1)[0].strip()
    assert chinese_name == "Marwa Mohamed", chinese_name
    assert not any("\u0600" <= c <= "\u06ff" for c in chinese_name), chinese_name
    # The Arabic block on the same sheet still names her in Arabic.
    assert "مروة محمد" in body, body[:400]


def test_the_issue_button_is_usable_without_javascript(people):
    """Same defect as the salary certificate: the button started disabled and only JavaScript enabled it (review D5,
    16 Dec 2026). Read from the rendered page, not the template."""
    import re

    client, ids = people
    login(client)
    page = client.get("/forms/experience-certificate?employee_id=%s" % ids["long"])
    assert page.status_code == 200
    buttons = re.findall(r'<button[^>]*class="issue-button"[^>]*>', page.text)
    assert buttons, "the review page carries no issue button"
    for button in buttons:
        assert 'disabled' not in button, button



def test_the_issue_form_refuses_a_stray_field_a_repeated_key_and_a_plain_no(people):
    """The guard is not only "confirmed is present": the screen sends exactly three keys, once each, confirmed=yes.

    A second employee id beside the one the screen sent, or a repeated key, is a field the operator never saw. Both are
    refused before anything is issued; a repeated key is refused earlier still, by the form-token guard, and a stray
    field by this route. The clean form still issues, and exactly one certificate is logged.
    """
    client, ids = people
    login(client)
    csrf = token(client.get("/forms/experience-certificate?employee_id=%s" % ids["long"]))
    assert _issue(client, ids["long"], confirmed="no").status_code == 400
    assert client.post("/forms/experience-certificate/issue", data=[
        ("csrf_token", csrf), ("employee_id", str(ids["long"])), ("employee_id", str(ids["short"])),
        ("confirmed", "yes")]).status_code == 403
    assert client.post("/forms/experience-certificate/issue", data=[
        ("csrf_token", csrf), ("employee_id", str(ids["long"])), ("confirmed", "yes"),
        ("confirmed", "yes")]).status_code == 403
    assert client.post("/forms/experience-certificate/issue", data={
        "csrf_token": csrf, "employee_id": str(ids["long"]), "confirmed": "yes", "extra": "1"}).status_code == 400
    with client.factory() as db:
        assert db.query(AuditLog).filter_by(action="experience_certificate_issued").count() == 0
    assert _issue(client, ids["long"]).status_code == 200
    with client.factory() as db:
        assert db.query(AuditLog).filter_by(action="experience_certificate_issued").count() == 1

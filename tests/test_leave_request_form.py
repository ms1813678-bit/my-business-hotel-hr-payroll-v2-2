"""Request forms (leave, permission, overtime): one sheet and one field set, Arabic with Chinese beneath in those two UIs
and English only in the English UI, tick boxes for choices. Leave: return date, balance before/after, roles. Synthetic data."""
import re
from datetime import date
from decimal import Decimal

import pytest

from app import forms_requests
from app.ar_translit import latin_name
from app.models import Department, Employee, LeaveBalanceTransaction, LeaveRecord, LeaveType
from tests.test_forms_screens import forms_client, login  # noqa: F401

ARABIC = re.compile(r"[\u0600-\u06FF]")


@pytest.fixture()
def leave_data(forms_client):  # noqa: F811
    with forms_client.factory() as db:
        dept = db.query(Department).first() or Department(name="Housekeeping")
        db.add(dept)
        db.flush()
        emp = Employee(code="L1", full_name="Test Leave", department_id=dept.id, position="Receptionist",
                       hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"), daily_hours=Decimal("8"))
        annual = LeaveType(code="annual_t", name_ar="سنوية", name_en="Annual", is_paid=True, tracks_balance=True)
        unpaid = LeaveType(code="unpaid_t", name_ar="بدون أجر", name_en="Unpaid", is_paid=False, tracks_balance=False)
        custom = LeaveType(code="custom_t", name_ar="إجازة خاصة", name_en="Special", is_paid=True, tracks_balance=False)
        db.add_all([emp, annual, unpaid, custom])
        db.flush()
        db.add(LeaveBalanceTransaction(employee_id=emp.id, leave_type_id=annual.id, transaction_type="opening",
                                       days_delta=Decimal("21"), reason="opening", created_by="t"))
        paid = LeaveRecord(employee_id=emp.id, leave_type_id=annual.id, start_date=date(2026, 12, 10),
                           end_date=date(2026, 12, 12), calendar_days=3, charged_days=Decimal("3"), reason="سفر", status="draft",
                           created_by="t")
        free = LeaveRecord(employee_id=emp.id, leave_type_id=unpaid.id, start_date=date(2026, 12, 30),
                           end_date=date(2026, 12, 31), calendar_days=2, charged_days=Decimal("2"), reason="ظرف", status="draft",
                           created_by="t")
        done = LeaveRecord(employee_id=emp.id, leave_type_id=annual.id, start_date=date(2026, 1, 4),
                           end_date=date(2026, 1, 4), calendar_days=1, charged_days=Decimal("1"), reason="x", status="confirmed",
                           created_by="t")
        db.add_all([paid, free, done])
        db.commit()
        return forms_client, dict(emp=emp.id, paid=paid.id, free=free.id, done=done.id)


def _count(body, word):
    return len(re.findall(re.escape(word), body))


def test_blank_leave_sheet_is_one_field_set_with_boxes_and_chinese_under_each_label(leave_data):
    client, _ = leave_data
    login(client)
    body = client.get("/forms/leave").text
    assert body.count('class="sheet"') == 1 and _count(body, "استمارة طلب إجازة") == 2   # <title> and the band, once each
    for ar, zh in (("تاريخ العودة", "复工日期"), ("الرصيد قبل الطلب", "申请前余额"), ("نوع الإجازة", "请假类型"),
                   ("مدير الموارد البشرية", "人力资源经理")):
        assert _count(body, ar) == 1 and _count(body, zh) == 1          # every label once, never duplicated per language
    assert _count(body, 'class="box"') == 3 and "سنوية" in body and "年假" in body
    assert "M.Y. Business Hotel" in body and "Leave Request Form" not in body


def test_filled_draft_prints_return_day_after_balances_and_a_ticked_box(leave_data):
    client, ids = leave_data
    login(client)
    body = client.get("/forms/leave?leave_id=%s" % ids["paid"]).text
    assert "13/12/2026" in body and "10/12/2026" in body and "12/12/2026" in body
    assert _count(body, "&#10003;") == 1 and "Test Leave" in body and "Receptionist" in body


def test_unpaid_leave_leaves_the_balances_blank_and_crosses_month_end(leave_data):
    client, ids = leave_data
    login(client)
    body = client.get("/forms/leave?leave_id=%s" % ids["free"]).text
    assert "01/01/2027" in body and _count(body, "&#10003;") == 1
    assert "<bdi>21</bdi>" not in body and "<bdi>19</bdi>" not in body


def test_a_type_without_an_approved_chinese_name_shows_arabic_only(leave_data):
    client, _ = leave_data
    login(client)
    body = client.get("/forms/leave").text
    assert "إجازة خاصة" in body and _count(body, 'class="box"') == 3


def test_values_helper_balances(leave_data):
    client, ids = leave_data
    with client.factory() as db:
        rec, emp = db.get(LeaveRecord, ids["paid"]), db.get(Employee, ids["emp"])
        values = forms_requests.leave_values(emp, rec, db.get(LeaveType, rec.leave_type_id), Decimal("21.0"), "2026-12-05")
        assert values["الرصيد قبل الطلب"] == "21" and values["الرصيد بعد الطلب"] == "18"
        free = db.get(LeaveRecord, ids["free"])
        values = forms_requests.leave_values(emp, free, db.get(LeaveType, free.leave_type_id), Decimal("21"), "2026-12-05")
        assert "الرصيد قبل الطلب" not in values


def test_only_a_draft_fills_the_form_and_the_form_is_in_the_index(leave_data):
    client, ids = leave_data
    login(client)
    assert client.get("/forms/leave?leave_id=%s" % ids["done"]).status_code == 404
    assert client.get("/forms/leave?leave_id=99999").status_code == 404
    assert 'href="/forms/leave"' in client.get("/forms").text


@pytest.mark.parametrize("url,title,title_en", [("/forms/leave", "استمارة طلب إجازة", "Leave Request Form"),
                                                ("/forms/permission", "استمارة إذن تأخير وانصراف",
                                                 "Late Arrival and Early Leave Permission Form"),
                                                ("/forms/overtime", "الوقت الإضافي", "Overtime Request Form")])
def test_every_request_form_is_one_sheet_arabic_and_chinese_here_and_english_there(leave_data, url, title, title_en):
    """One sheet in every UI: Arabic with Chinese beneath in the Arabic and Chinese UIs, English only in the English UI
    (Mo, 5 Dec 2026 18:36)."""
    client, _ = leave_data
    login(client)
    pages = {}
    for lang in ("ar", "zh", "en"):
        client.cookies.set("my_hr_language", lang)
        pages[lang] = re.sub(r"<html[^>]*>", "<html>", client.get(url).text, count=1)   # the shell sets lang/dir only
    # The paper itself is the same in the Arabic and Chinese UIs; only the toolbar words follow the UI language.
    paper = {lang: text.split('<section class="sheet', 1)[1] for lang, text in pages.items()}
    assert paper["ar"] == paper["zh"]
    body = paper["ar"]
    assert body.count('class="num"') >= 3 and title in body and "M.Y. Business Hotel" in body
    assert "Signature" not in body
    english = paper["en"]
    assert title_en in english and title not in english
    assert not ARABIC.search(english) and not re.search(r"[\u4e00-\u9fff]", english)


def test_every_label_title_and_signature_has_a_chinese_line():
    """Not only a count: each printed Arabic label, the title and both signatures carry a non-empty Chinese line."""
    types = [type("T", (), dict(name_ar=a, name_zh=""))() for a in ("سنوية", "مرضية", "عارضة / طارئة", "بدون أجر", "عطلة رسمية", "راحة أسبوعية")]
    for form in (forms_requests.leave_form({}, types), forms_requests.permission_form(), forms_requests.overtime_form()):
        assert form.title_zh and form.title_zh != form.title_ar
        for section in form.sections:
            for row in section:
                for item in row:
                    assert item.zh, item.ar
                    for ar, zh, en, _ticked in item.options:
                        assert zh, ar
                        assert en and not ARABIC.search(en), ar
                    assert item.en and not ARABIC.search(item.en), item.ar
            assert form.title_en and not ARABIC.search(form.title_en)
        assert [(zh, en) for _ar, zh, en in form.signatures] == [("员工签名", "Employee Signature"),
                                                                ("人力资源经理", "HR Manager")]
    assert forms_requests.permission_form().title_zh == "迟到和早退许可申请表"

def test_english_sheet_says_to_and_writes_a_date_with_its_month_name(leave_data):
    """English sheet only (Mo, 5 Dec 2026, through Main 18:41): the field label is "To", not the catalog's "to" that would
    print lowercase, and a date reads 05 Dec 2026 so 05/12 cannot be taken for 12 May. The Arabic sheet keeps dd/mm/yyyy."""
    client, ids = leave_data
    login(client)
    from datetime import datetime
    from app.models import CAIRO_TZ
    today = datetime.now(CAIRO_TZ).date()
    month = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")[today.month - 1]
    english_date = f"{today.day:02d} {month} {today.year}"
    slash_date = f"{today.day:02d}/{today.month:02d}/{today.year}"

    client.cookies.set("my_hr_language", "en")
    body = client.get(f"/forms/permission?employee_id={ids['emp']}").text
    assert ">To<" in body and ">to<" not in body          # a field label, capitalised, without touching the shared catalog
    assert english_date in body and slash_date not in body
    assert "Overtime Request Form" in client.get("/forms/overtime").text

    client.cookies.set("my_hr_language", "ar")
    body = client.get(f"/forms/permission?employee_id={ids['emp']}").text
    assert slash_date in body and english_date not in body

def test_the_employee_block_follows_the_sheet_language_and_fills_the_department(leave_data):
    """Review of a0c3e1f (Main, 5 Dec 2026 18:50): the English sheet was printing the Arabic name, and the department
    printed empty on every filled form."""
    client, ids = leave_data
    login(client)
    from app import forms_requests
    from app.models import Department, Employee
    with client.factory() as db:
        dept = db.query(Department).first()
        both = db.query(Employee).filter(Employee.id == ids["emp"]).one()
        both_name, both_latin_name, dept_name = both.full_name, (both.full_name_latin or both.full_name), dept.name
        no_latin = Employee(code="L2", full_name="موظف بلا لاتيني", department_id=dept.id, position="Receptionist",
                            hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"),
                            daily_hours=Decimal("8"))
        db.add(no_latin)
        db.commit()
        latin = forms_requests.prefill(both, "2026-12-05", "en")
        arabic = forms_requests.prefill(both, "2026-12-05", "ar")
        fallback = forms_requests.prefill(no_latin, "2026-12-05", "en")
    assert latin["اسم الموظف"] == both_latin_name
    assert arabic["اسم الموظف"] == both_name
    # No Latin spelling stored: the English sheet carries the generated one, never the Arabic name and never blank.
    # Mo, 1 Dec 2026 12:59:16 (wamid.HBgMMjAxNTAwMDY5Mzc1FQIAEhggQTVCOUY3NjYyNDY2NzQyQ0FCMjMzNzM1NjgyOTRCOUA):
    # the name is entered in Arabic and the English is generated for the other two languages.
    generated = fallback["اسم الموظف"]
    assert generated == latin_name(no_latin), generated
    assert generated and not ARABIC.search(generated), generated
    assert latin["القسم"] == dept_name and arabic["القسم"] == dept_name   # the department is no longer empty

@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_every_leave_type_is_printed_with_its_box_and_exactly_one_ticked(leave_data, language):
    """Main, 5 Dec 2026 19:00: a render showed one leave type where there should be four. Every active type is printed
    with its own box on all three sheets, and exactly one is ticked."""
    client, ids = leave_data
    login(client)
    client.cookies.set("my_hr_language", language)
    body = client.get(f"/forms/leave?leave_id={ids['paid']}").text
    with client.factory() as db:
        types = db.query(LeaveType).filter(LeaveType.active.is_(True)).all()
        arabic = [t.name_ar for t in types]
        english = [(t.name_en or t.name_ar) for t in types]
    assert len(arabic) >= 3, arabic
    assert body.count('class="box"') == len(arabic)
    assert body.count("&#10003;") == 1
    # The Arabic sheet and the Chinese sheet print the Arabic type name; the English sheet prints the English one.
    printed = english if language == "en" else arabic
    for name in printed:
        assert body.count(name) == 1, (language, name)

def test_a_long_leave_type_name_wraps_inside_its_box(leave_data):
    """Main, 5 Dec 2026 19:04: a long type name ran over the box beside it. The name is printed whole and the box lets it
    wrap instead of pushing past its column."""
    client, ids = leave_data
    login(client)
    long_name = "إجازة خاصة طويلة الاسم جدًا لموظفي الإدارة الليلية بالفرع الثاني"
    with client.factory() as db:
        db.add(LeaveType(code="long_t", name_ar=long_name, name_en="Long named leave", is_paid=True,
                         tracks_balance=False))
        db.commit()
    body = client.get(f"/forms/leave?leave_id={ids['paid']}").text
    assert body.count(long_name) == 1
    assert ".cb .l { white-space: normal" in body      # the choice label wraps inside its own box
    assert ".cb { display: flex; align-items: center; gap: 2mm; width: 31%; min-width: 0; }" in body


def test_the_form_prints_calendar_days_and_charged_days_separately(forms_client):  # noqa: F811
    """FORMS-2 (9 Dec 2026): the sheet printed the calendar days under the days label while the balance was deducted by
    the charged days, so a request covering a weekend showed a number the balance never used."""
    with forms_client.factory() as db:
        dept = db.query(Department).first() or Department(name="Housekeeping")
        db.add(dept)
        db.flush()
        emp = Employee(code="L2", full_name="Test Charged", department_id=dept.id, position="Receptionist",
                       hire_date=date(2024, 1, 1), status="active", basic_salary=Decimal("5000"),
                       daily_hours=Decimal("8"))
        annual = LeaveType(code="annual_c", name_ar="سنوية", name_en="Annual", is_paid=True, tracks_balance=True)
        db.add_all([emp, annual])
        db.flush()
        record = LeaveRecord(employee_id=emp.id, leave_type_id=annual.id, start_date=date(2026, 12, 10),
                             end_date=date(2026, 12, 14), calendar_days=5, charged_days=Decimal("3"), reason="سفر",
                             status="draft", created_by="t")
        db.add(record)
        db.flush()
        values = forms_requests.leave_values(emp, record, annual, Decimal("21"), "2026-12-05")
    assert values["أيام تقويمية"] == "5"
    assert values["أيام محتسبة"] == "3"
    assert "عدد الأيام" not in values, "the single ambiguous day count is gone"
    assert values["الرصيد بعد الطلب"] == "18", "the balance still follows the charged days"
    labels = [label for section in forms_requests.LEAVE_SECTIONS for line in section for label in line]
    assert "أيام تقويمية" in labels and "أيام محتسبة" in labels

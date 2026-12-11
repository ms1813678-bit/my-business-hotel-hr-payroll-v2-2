"""Salary advance request form (طلب سلفة): blank and filled sheets, language rule, data source, route, audit."""
import dataclasses
import re
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

import app.print_layout as print_layout
from app import forms_advance
from app.form_layout import GridSection, PlanSection, doc_texts, render_form, sheet_kind
from app.models import AdminAccount, AdvanceInstallment, AdvanceRequest, AuditLog, Employee
from tests.test_advance_routes import advance_client, csrf, login, submit_advance  # noqa: F401

ARABIC = re.compile(r"[\u0600-\u06ff]")
CJK = re.compile(r"[\u3400-\u9fff]")
LATIN = re.compile(r"[A-Za-z]")
HOTEL = ("M.Y. BUSINESS HOTEL", "M.Y. Business Hotel")


def sample(**changes):
    base = forms_advance.AdvanceFormData(
        request_id=12, request_date=date(2026, 11, 17), employee_name="محمد أحمد", employee_code="MY-0001",
        department="Front Office", position="Receptionist", hire_date=date(2024, 1, 1), amount=Decimal("1250.50"),
        basic_salary=Decimal("5000.00"), outstanding=Decimal("300.00"), reason="ظروف عائلية", advance_type="installment",
        installment_amounts=(Decimal("625.25"), Decimal("625.25")), first_month=date(2026, 11, 1),
        last_month=date(2026, 12, 1))
    return dataclasses.replace(base, **changes)


def pages(pdf: bytes) -> int:
    return len(re.findall(rb"/Type /Page\b", pdf))


def printed_lines(pdf: bytes) -> list:
    """The lines a reader sees, read back out of the real PDF."""
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    return [line for line in unicodedata.normalize("NFKC", out).splitlines() if line.strip()]


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext is needed to read the printed sheet back")
@pytest.mark.parametrize("language", ["ar", "zh", "en"])
def test_the_printed_header_carries_the_hotel_name_once(language):
    # 6 Dec 2026: the Arabic and Chinese headers printed the name twice, upper case above title case, while the
    # English header printed it once. One name per header in all three, the logo still beside it.
    content = render_form(forms_advance.build_advance_form(None, language), language)
    pdf = content[0] if isinstance(content, tuple) else content
    header = printed_lines(pdf)[:4]
    assert sum(line.upper().count("M.Y. BUSINESS HOTEL") for line in header) == 1, header


@pytest.mark.parametrize("amount,words", [
    ("1", "Only One Egyptian Pound"),
    ("21", "Only Twenty One Egyptian Pounds"),
    ("100", "Only One Hundred Egyptian Pounds"),
    ("1250.50", "Only One Thousand Two Hundred and Fifty Egyptian Pounds and Fifty Piastres"),
    ("1000000", "Only One Million Egyptian Pounds"),
    ("0.05", "Only Zero Egyptian Pounds and Five Piastres"),
])
def test_the_english_words_are_the_ones_the_payslip_uses(amount, words):
    """Two spellings of the same amount reached the same employee: the form's own copy wrote lower case, dropped the
    "and" and printed piastres as digits. The form now asks the payslip's function (10 Dec 2026)."""
    from app.salary_words import currency_words_en

    # The words name the currency and "Only" stands in front of them, the way the receipt and the payslip print it
    # (11 Dec 2026). The form used to put the "only" after the words: two shapes for one line.
    assert "Only " + currency_words_en(Decimal(amount)) == words


def test_the_form_no_longer_carries_its_own_english_amount_words():
    assert not hasattr(forms_advance, "amount_words_en")
    for bad in ("-1", "1.234", "NaN"):
        with pytest.raises(ValueError):
            from app.salary_words import currency_words_en

            currency_words_en(Decimal(bad))


def test_language_picks_the_sheet():
    assert [sheet_kind(x) for x in ("ar", "zh", "en")] == ["ar_zh", "ar_zh", "en"]


def test_english_sheet_has_no_arabic_or_chinese():
    for data in (None, sample(employee_name="Mohamed Ahmed", reason="Family emergency")):
        for text in doc_texts(forms_advance.build_advance_form(data, "en"), "en"):
            assert not ARABIC.search(text) and not CJK.search(text), text


def test_arabic_chinese_sheet_labels_have_no_english():
    for language in ("ar", "zh"):
        doc = forms_advance.build_advance_form(None, language)
        texts = doc_texts(doc, "ar_zh")
        assert any(ARABIC.search(t) for t in texts) and any(CJK.search(t) for t in texts)
        for text in texts:
            assert not LATIN.search(text), text


def test_blank_sheet_carries_no_data():
    doc = forms_advance.build_advance_form(None, "ar")
    assert doc.number == forms_advance.BLANK_LINE and "___" in doc.date
    for section in doc.sections:
        if isinstance(section, (GridSection, PlanSection)):
            for row in section.rows:
                for field in row:
                    assert field.lines == ()
        if isinstance(section, PlanSection):
            assert not any(choice.checked for choice in section.choices)
    assert not any(ch.isdigit() for t in doc_texts(doc, "ar_zh") for ch in t.replace("___", ""))


def test_filled_installment_sheet_values():
    doc = forms_advance.build_advance_form(sample(), "ar")
    values = {f.label.en: f.lines for s in doc.sections if isinstance(s, (GridSection, PlanSection)) for r in s.rows for f in r}
    assert doc.number == "12" and doc.date == "17/11/2026"
    assert values["Employee name"] == ("محمد أحمد",) and values["Employee ID"] == ("MY-0001",)
    assert values["Hire date"] == ("01/01/2024",)
    # Mo, 5 Dec 2026 (applied to this form on 6 Dec, item 2): printed money carries no piastres. The two
    # installments print whole and still add up to the printed principal: 625 + 626 = 1,251.
    assert values["Amount requested (EGP)"] == ("1,251",) and values["Basic salary"] == ("5,000",)
    assert values["Outstanding advance balance"] == ("300",)
    assert values["Number of installments (months)"] == ("2",) and values["Monthly installment (EGP)"] == ("625 / 626",)
    assert values["First deduction month"] == ("11/2026",) and values["Last deduction month"] == ("12/2026",)
    plan = next(s for s in doc.sections if isinstance(s, PlanSection))
    assert [c.checked for c in plan.choices] == [False, True]
    amount_words = values["Amount in words"]
    assert len(amount_words) == 2 and ARABIC.search(amount_words[0]) and CJK.search(amount_words[1])


def test_filled_english_sheet_has_english_words_and_regular_plan():
    doc = forms_advance.build_advance_form(sample(advance_type="regular", installment_amounts=(Decimal("1250.50"),),
                                                  first_month=date(2026, 12, 1), last_month=date(2026, 12, 1)), "en")
    plan = next(s for s in doc.sections if isinstance(s, PlanSection))
    assert [c.checked for c in plan.choices] == [True, False]
    words = [f.lines for s in doc.sections if isinstance(s, GridSection) for r in s.rows for f in r if f.label.en == "Amount in words"]
    # The words follow the figure printed beside them (7 Dec 2026, batch 50 item 1): 1,250.50 prints as 1,251,
    # so the words say fifty-one pounds and no piastres. This pin used to expect the stored amount in words beside a
    # rounded figure, which is the defect.
    # The spelling is the payslip's: Title Case, "and" inside the number, piastres in words (10 Dec 2026).
    assert words == [("Only One Thousand Two Hundred and Fifty One Egyptian Pounds",)]


def test_unequal_installments_show_first_and_last():
    doc = forms_advance.build_advance_form(
        sample(amount=Decimal("1000.00"),
               installment_amounts=(Decimal("333.34"), Decimal("333.33"), Decimal("333.33"))), "en")
    plan = next(s for s in doc.sections if isinstance(s, PlanSection))
    monthly = [f.lines for r in plan.rows for f in r if f.label.en == "Monthly installment (EGP)"]
    # 7 Dec 2026: whole pounds must still reach the principal on the sheet the employee signs, so the last
    # installment absorbs the rounding difference: 333 + 333 + 334 = 1,000.
    assert monthly == [("333 / 334",)]
    from app.forms_advance import printed_installments
    assert sum(printed_installments((Decimal("333.34"), Decimal("333.33"), Decimal("333.33")), Decimal("1000"))) == 1000


def test_pending_request_without_schedule_leaves_plan_numbers_empty():
    doc = forms_advance.build_advance_form(sample(installment_amounts=(), first_month=None, last_month=None), "en")
    plan = next(s for s in doc.sections if isinstance(s, PlanSection))
    assert all(f.lines == () for r in plan.rows for f in r)
    assert plan.choices[1].checked


@pytest.mark.parametrize("language", ["ar", "en"])
def test_pdf_is_one_page_blank_and_filled(language):
    for data in (None, sample()):
        pdf = render_form(forms_advance.build_advance_form(data, language), language)
        assert pdf.startswith(b"%PDF") and pages(pdf) == 1


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_the_header_carries_the_logo_beside_the_hotel_name(language, monkeypatch):
    """The logo sits in the header beside the hotel name and the vertical band keeps its shape.

    Mo picked this of the three mockups (5 Dec 2026, 19:34). The logo drawing is the only image on
    the sheet, so its absence is visible in the PDF bytes when the slot is empty.
    """
    for data in (None, sample()):
        pdf = render_form(forms_advance.build_advance_form(data, language), language)
        assert pdf.count(b"/Subtype /Image") >= 1 and pages(pdf) == 1
    monkeypatch.setattr(print_layout, "PRINT_LOGO_URL", None)
    without = render_form(forms_advance.build_advance_form(sample(), language), language)
    assert b"/Subtype /Image" not in without and pages(without) == 1


def _page_content(pdf: bytes) -> str:
    """The decoded page content stream (reportlab writes it ASCII85 then Flate)."""
    import base64
    import zlib

    for raw in re.findall(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:
            data = zlib.decompress(base64.a85decode(raw.strip(), adobe=True))
        except Exception:
            continue
        text = data.decode("latin-1")
        if " re" in text and " rg" in text:
            return text
    raise AssertionError("page content stream not found")


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_paper_is_painted_white_before_the_band(language):
    """The sheet's paper is white; only the label cells are cream (Mo, 5 Dec 2026, 19:37)."""
    stream = _page_content(render_form(forms_advance.build_advance_form(None, language), language))
    white = stream.index("1 1 1 rg")
    assert "n 0 0 595.2756 841.8898 re f*" in stream[white:white + 80]  # the full A4 page
    assert white < stream.index(".07451 .12549 .247059 rg")  # painted first, the navy band goes on top


def test_long_reason_keeps_all_text_and_stays_one_page_at_normal_length():
    ok = render_form(forms_advance.build_advance_form(sample(reason="سبب " * 150), "ar"), "ar")
    assert pages(ok) == 1
    # A reason too long for one sheet is refused and names the field; a second page is never printed.
    # 2,000 repeats (8,000 characters), not 500: at 500 the sheet sits on the one-page boundary and the runner's
    # Arabic font decides it (7 Dec 2026, Windows CI: the same 500-repeat sheet is two pages under DejaVu and one
    # page at 6.2pt under a narrower Arabic font, and Windows picks Arial first). The refusal is still decided by the
    # rendered page count, never by a character budget; this length only makes the premise true on any runner. It
    # was measured against every Arabic-capable font installed here (61 of them): none fits this sheet on one page.
    with pytest.raises(ValueError) as refused:
        render_form(forms_advance.build_advance_form(sample(reason="سبب " * 2000), "ar"), "ar")
    assert "One sheet only" in str(refused.value) and "Reason for Advance" in str(refused.value)


def test_a_reason_taller_than_the_page_is_refused_not_a_layout_crash():
    """A box taller than one page cannot be laid out at all: reportlab raises instead of splitting it.

    6 Dec 2026: a form that does not fit one sheet refuses on the page, never with a server error. The first
    fix caught only the two-page answer, so a long enough reason still escaped render_form as reportlab's layout
    error and the route answered 500 (7 Dec 2026, Windows CI). Same refusal, no new wording.
    """
    from reportlab.platypus.doctemplate import LayoutError

    import app.form_layout as form_layout

    doc = forms_advance.build_advance_form(sample(reason="سبب " * 2000), "ar")
    with pytest.raises(LayoutError):
        form_layout._render(doc, "ar", 10)
    with pytest.raises(ValueError) as refused:
        render_form(doc, "ar")
    assert "One sheet only" in str(refused.value) and "Reason for Advance" in str(refused.value)


def _make_request(db, employee, status="approved", amount="1000.00", applied=0, extra_installments=()):
    request = AdvanceRequest(
        employee_id=employee.id, request_date=date(2026, 10, 16), payroll_month=date(2026, 10, 1), amount=Decimal(amount),
        advance_type="installment", salary_basis=Decimal("5000.00"), reason="سبب", status=status, created_by="t")
    db.add(request)
    db.flush()
    for number, (month, value, state) in enumerate(extra_installments, start=1):
        db.add(AdvanceInstallment(advance_request_id=request.id, installment_number=number, amount=Decimal(value),
                                  payroll_month=month, scheduled_payment_date=date(month.year, month.month, 5),
                                  status=state, created_at=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    db.flush()
    return request


def test_outstanding_balance_matches_screen_definition(advance_client):
    with advance_client.test_session_factory() as db:
        employee = db.scalar(select(Employee))
        target = _make_request(db, employee, status="pending")
        _make_request(db, employee, status="approved", amount="1000.00",
                      extra_installments=[(date(2026, 10, 1), "400.00", "applied"), (date(2026, 11, 1), "600.00", "scheduled")])
        _make_request(db, employee, status="rejected", amount="900.00")
        _make_request(db, employee, status="deducted", amount="800.00")
        db.commit()
        assert forms_advance.outstanding_balance(db, employee.id, target.id) == Decimal("600.00")
        assert forms_advance.outstanding_balance(db, employee.id, 0) == Decimal("1600.00")


def test_loader_reads_record_and_names_by_language(advance_client):
    with advance_client.test_session_factory() as db:
        employee = db.scalar(select(Employee))
        employee.full_name = "موظف تجريبي"
        employee.full_name_latin = "Test Employee"
        request = _make_request(db, employee, status="approved", amount="900.00", extra_installments=[
            (date(2026, 11, 1), "450.00", "scheduled"), (date(2026, 12, 1), "450.00", "scheduled"),
            (date(2027, 1, 1), "1.00", "cancelled")])
        db.commit()
        ar = forms_advance.load_advance_form_data(db, request.id, "ar")
        zh = forms_advance.load_advance_form_data(db, request.id, "zh")
        en = forms_advance.load_advance_form_data(db, request.id, "en")
        assert ar.employee_name == "موظف تجريبي" and zh.employee_name == en.employee_name == "Test Employee"
        assert ar.amount == Decimal("900.00") and ar.basic_salary == Decimal("5000.00")
        assert ar.installment_amounts == (Decimal("450.00"), Decimal("450.00"))
        assert (ar.first_month, ar.last_month) == (date(2026, 11, 1), date(2026, 12, 1))
        assert forms_advance.load_advance_form_data(db, 999999, "ar") is None


def test_routes_blank_and_filled_with_audit_and_no_other_change(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))
    assert submit_advance(client, token).status_code == 303
    with client.test_session_factory() as db:
        request = db.scalar(select(AdvanceRequest))
        before = (request.status, request.amount, request.salary_basis, request.payroll_month, request.reason)
        request_id = request.id
        assert db.scalar(select(AdvanceInstallment.id)) is None
    for language in ("ar", "zh", "en"):
        client.cookies.set("my_hr_language", language)
        blank = client.get("/advances/form.pdf")
        filled = client.get(f"/advances/{request_id}/form.pdf")
        for response in (blank, filled):
            assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
            assert response.headers["cache-control"] == "no-store"
            assert response.content.startswith(b"%PDF") and pages(response.content) == 1
    with client.test_session_factory() as db:
        request = db.get(AdvanceRequest, request_id)
        assert (request.status, request.amount, request.salary_basis, request.payroll_month, request.reason) == before
        assert db.scalar(select(AdvanceInstallment.id)) is None
        assert len(db.scalars(select(AdvanceRequest)).all()) == 1
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "advance_form_printed")).all()
        assert sorted((log.entity_type, log.entity_id) for log in logs) == sorted(
            [("advance_form", "blank")] * 3 + [("advance_request", str(request_id))] * 3)
        assert {log.actor for log in logs} == {"advance-admin"}
        assert db.scalar(select(AdminAccount.id)) is not None


def test_english_ui_prints_the_english_sheet(advance_client, monkeypatch):
    """Mo, 5 Dec 2026 18:36: the English UI prints the form in English; Arabic and Chinese UIs keep the AR+ZH sheet."""
    from app import advance_form_routes
    assert [advance_form_routes.sheet_language(x) for x in ("ar", "zh", "en")] == ["ar", "zh", "en"]
    seen = []
    real = advance_form_routes.render_form
    monkeypatch.setattr(advance_form_routes, "render_form", lambda doc, lang: seen.append(sheet_kind(lang)) or real(doc, lang))
    client = advance_client
    login(client)
    for language in ("ar", "zh", "en"):
        client.cookies.set("my_hr_language", language)
        assert client.get("/advances/form.pdf").status_code == 200
    assert seen == ["ar_zh", "ar_zh", "en"]


def test_unknown_request_is_404_without_audit_and_login_is_required(advance_client):
    client = advance_client
    anonymous = client.get("/advances/form.pdf", follow_redirects=False)
    assert anonymous.status_code in (303, 401, 403)
    assert client.get("/advances/1/form.pdf", follow_redirects=False).status_code in (303, 401, 403)
    login(client)
    assert client.get("/advances/999999/form.pdf").status_code == 404
    with client.test_session_factory() as db:
        assert db.scalar(select(AuditLog.id).where(AuditLog.action == "advance_form_printed")) is None


def test_advances_screen_links_to_the_forms(advance_client):
    client = advance_client
    login(client)
    token = csrf(client.get("/advances"))
    assert submit_advance(client, token).status_code == 303
    page = client.get("/advances?tab=all")
    assert 'href="/advances/form.pdf"' in page.text
    assert re.search(r'href="/advances/\d+/form\.pdf"', page.text)


def test_blank_button_label_and_translations(advance_client):
    from app.i18n import EN, ZH
    client = advance_client
    login(client)
    assert "طباعة النموذج فاضي" in client.get("/advances").text
    assert EN["طباعة النموذج فاضي"] == "Print blank form" and ZH["طباعة النموذج فاضي"] == "打印空白表"
    client.cookies.set("my_hr_language", "en")
    page = client.get("/advances").text
    assert "Print blank form" in page and "طباعة النموذج فاضي" not in page


def test_a_reason_too_long_for_one_sheet_is_refused_on_the_page(advance_client):
    """6 Dec 2026: this raised a 500 with an English message instead of refusing on the page."""
    client = advance_client
    login(client)
    with client.test_session_factory() as db:
        employee = db.scalar(select(Employee))
        request = AdvanceRequest(
            employee_id=employee.id, request_date=date(2026, 10, 16), payroll_month=date(2026, 10, 1),
            amount=Decimal("1000.00"), advance_type="regular", salary_basis=Decimal("5000.00"),
            reason="سبب " * 2000, status="approved", created_by="t",
        )
        db.add(request)
        db.commit()
        request_id = request.id
    response = client.get(f"/advances/{request_id}/form.pdf", follow_redirects=False)
    assert response.status_code == 400
    # the sentence, 10 Dec 2026: it names the field the user sees, so they know what to shorten.
    assert "تعذر الطباعة: النموذج أطول من صفحة واحدة." in response.text
    assert "سبب السلفة" in response.text
    assert "تعذر إكمال العملية." not in response.text
    # Nothing was printed, so nothing is recorded as printed.
    with client.test_session_factory() as db:
        assert db.scalars(select(AuditLog).where(AuditLog.action == "advance_form_printed")).all() == []


def test_the_refusal_names_a_box_section_once():
    """6 Dec 2026: the message read 'field "X" in section "X"' for a box section."""
    from app.form_layout import _longest_text

    doc = forms_advance.build_advance_form(sample(reason="سبب " * 500), "ar")
    message = _longest_text(doc, "en")
    assert message.count("Reason for Advance") == 1, message
    assert message == "Reason for Advance", message  # the section title once, not 'field "X" in section "X"'"

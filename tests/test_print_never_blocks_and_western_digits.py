"""Payroll printouts never block on a translated field, stay on one page where they must, and print Western digits.

Mo's decisions, 7 Dec 2026: printing never waits on an empty Latin name or an empty Chinese title;
the payslip and the employee card each fit one page (the card gives up change-log rows, never a second page);
every payroll document prints Western digits. Synthetic data only.
"""
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Department, Employee, EmployeeChange, PayrollItem, PayrollRun
from app.payroll_workflow import recompute_payroll_item

ARABIC_INDIC = {chr(code) for code in range(0x0660, 0x066A)} | {chr(code) for code in range(0x06F0, 0x06FA)}


def _pages(pdf: bytes) -> int:
    import re
    return len(re.findall(rb"/Type\s*/Page[^s]", pdf))


def _text(pdf: bytes) -> str:
    """The printed text layer, read with pdftotext (the tool the other print tests use)."""
    import shutil
    import subprocess
    import tempfile
    if not shutil.which("pdftotext"):
        pytest.skip("pdftotext is not available here")
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = handle.name
    try:
        return subprocess.run(["pdftotext", path, "-"], capture_output=True, text=True, encoding="utf-8").stdout
    finally:
        import os
        os.unlink(path)


@pytest.fixture()
def payroll():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = factory()
    dept = Department(name="الصيانة", name_en="Maintenance", active=True)
    db.add(dept)
    db.flush()
    run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 1),
                     status="approved", created_by="test")
    db.add(run)
    db.flush()
    employee = Employee(code="MY-PIN-0001", full_name="سارة يوسف محمود", full_name_latin="Sara Youssef Mahmoud",
                        department_id=dept.id, position="فني صيانة", position_en="Maintenance Technician",
                        hire_date=date(2025, 1, 1), status="active", basic_salary=Decimal("7000"),
                        daily_hours=Decimal("8"))
    db.add(employee)
    db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_name_snapshot=employee.full_name,
                       employee_name_latin_snapshot=employee.full_name_latin, employee_code_snapshot=employee.code,
                       department_name_snapshot=dept.name, department_name_en_snapshot=dept.name_en,
                       position_snapshot=employee.position, position_en_snapshot=employee.position_en,
                       salary_basis=Decimal("7000"), base_salary=Decimal("7000"), daily_hours=Decimal("8"))
    db.add(item)
    db.flush()
    recompute_payroll_item(item, run)
    db.commit()
    yield db, run, item, employee
    db.close()


def test_payslip_and_register_print_western_digits_in_every_language(payroll):
    import app.payroll_register as register
    import app.payslip as payslip

    db, run, item, _employee = payroll
    for language in ("ar", "en", "zh"):
        slip = payslip.build_payslip_pdf(run, item, (Decimal("0"), Decimal("0"), "unpaid"),
                                         datetime(2026, 12, 7, 12, 0), language=language)
        assert not (set(_text(slip)) & ARABIC_INDIC), f"Arabic-Indic digit on the {language} payslip"
        book = register.build_payroll_register_pdf(db, run, datetime(2026, 12, 7, 12, 0), language=language)
        assert not (set(_text(book)) & ARABIC_INDIC), f"Arabic-Indic digit on the {language} register"


def test_payslip_stays_on_one_page(payroll):
    import app.payslip as payslip

    db, run, item, _employee = payroll
    for language in ("ar", "en", "zh"):
        slip = payslip.build_payslip_pdf(run, item, (Decimal("0"), Decimal("0"), "unpaid"),
                                         datetime(2026, 12, 7, 12, 0), language=language)
        assert _pages(slip) == 1, f"the {language} payslip printed {_pages(slip)} pages"


def test_employee_card_is_one_page_and_names_the_changes_it_left_out(payroll):
    """Mo, 7 Dec 2026: the card is one page. A long change log gives up rows, never a second page."""
    import re

    import app.employee_card_pdf as card

    db, _run, _item, employee = payroll
    for index in range(12):
        db.add(EmployeeChange(employee_id=employee.id, field_name="position", old_value=f"وظيفة سابقة رقم {index}",
                              new_value=f"وظيفة حالية رقم {index}", effective_date=date(2026, 1 + index % 12, 1),
                              reason="تصحيح"))
    db.commit()
    for language in ("ar", "en", "zh"):
        pdf = card.build_employee_card_pdf(db, employee, datetime(2026, 12, 7, 12, 0), language=language)
        assert _pages(pdf) == 1, f"the {language} card printed {_pages(pdf)} pages"
    pdf = card.build_employee_card_pdf(db, employee, datetime(2026, 12, 7, 12, 0), language="en")
    text = _text(pdf)
    assert "M.Y. Business Hotel" in text
    match = re.search(r"Latest (\d+) changes only", text)
    assert match, "the card must say how many changes it printed"
    printed = int(match.group(1))
    # A zero would pass a "less than the total" check while printing "latest 0 changes only" on a card that has some.
    assert 1 <= printed <= 8, f"the card named {printed} of 12 changes"


def test_salary_certificate_spells_the_arabic_name_when_the_latin_name_is_empty():
    """10 Dec 2026 2:06pm (after the printed-forms sweep): the Arabic block takes the Arabic name and the English block
    takes the Latin one, and the hand-typed Latin box beats the generator. So an empty Latin box is spelled from the
    Arabic name, never printed as Arabic on the English sheet (the old fallback this test used to pin).

    The Chinese block is the third case and the opposite one (5 Dec 2026, restored 15 Dec after the code had reversed
    it): it carries the stored name, not the generated spelling. Both halves are pinned here, because a guard on one
    half lets the other come back."""
    from app.salary_certificate_text import paragraphs

    values = dict(employee_name="سارة يوسف محمود", national_id="29001011234567", start_date="2025-01-01",
                  date="2026-12-07", salary="7000", salary_words_ar="سبعة آلاف", salary_words_zh="七千",
                  latin_name="", bank_ar="بنك المشرق", bank_zh="Mashreq Bank")
    ar, zh, en = paragraphs(values)
    english = " ".join(en)
    assert "Sara Youssef Mahmoud" in english        # the generator spells the Arabic name for the English sheet
    assert "سارة يوسف محمود" not in english          # the Arabic name never reaches the English sheet
    assert "()" not in english                       # and the empty box is not printed as an empty bracket
    assert "سارة يوسف محمود" in " ".join(ar)         # the Arabic sheet keeps the Arabic name
    assert "سارة يوسف محمود" in " ".join(zh)         # the Chinese sheet carries the stored name
    assert "Sara Youssef Mahmoud" not in " ".join(zh)  # and never the generated Latin spelling


def test_a_name_with_nothing_to_spell_prints_as_it_stands():
    """The same decision's third case: a name already in Latin letters has nothing to transliterate and is printed
    unchanged, not dropped and not doubled."""
    from app.salary_certificate_text import paragraphs

    values = dict(employee_name="Sara Youssef Mahmoud", national_id="29001011234567", start_date="2025-01-01",
                  date="2026-12-07", salary="7000", salary_words_ar="سبعة آلاف", salary_words_zh="七千",
                  latin_name="", bank_ar="بنك المشرق", bank_zh="Mashreq Bank")
    ar, zh, en = paragraphs(values)
    assert "Sara Youssef Mahmoud" in " ".join(en)
    assert "()" not in " ".join(en)


def test_an_empty_name_refuses_with_a_translated_message():
    """No name at all is the one thing a certificate cannot do without. The refusal names the field, and the sentence
    exists in English and Chinese so the owner never reads Arabic on those screens."""
    from app.i18n import EN, ZH
    from app.salary_certificate_text import validate

    values = dict(employee_name="", national_id="29001011234567", start_date="2025-01-01", date="2026-12-07",
                  salary="7000", salary_words_ar="", salary_words_zh="", latin_name="", bank_ar="x", bank_zh="x")
    with pytest.raises(ValueError) as refusal:
        validate(values)
    sentence = str(refusal.value)
    assert "اسم الموظف" in sentence
    assert sentence in EN and sentence in ZH, "the refusal must be translated, not Arabic on the English screen"
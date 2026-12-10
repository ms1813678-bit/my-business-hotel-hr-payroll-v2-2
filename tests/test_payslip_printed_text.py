"""The printed payslip, read back out of the real PDF with pdftotext.

Main, 6 Dec 2026 (batch 45 item 5): the approved payslip lines were only ever checked against what the builder was
handed. This module reads what a person holding the paper sees: the Chinese amount in words under the Arabic one,
the bilingual receipt signature and date, two receipt rows built the same way, and nothing that was removed (no
payment date, no footer).
"""
import re
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.payslip import build_payslip_pdf
from app.salary_words import currency_words
from tests.test_payslip import factory, load_run_item  # noqa: F401,F811  (fixtures reused from the payslip module)

pytestmark = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="pdftotext is needed to read the printed payslip back"
)

SIGNATURE_ZH = "员工签收签名"
DATE_ZH = "日期"


def _printed_text(pdf: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout
    finally:
        path.unlink(missing_ok=True)
    # pdftotext returns shaped Arabic presentation forms; NFKC maps them back to the letters we can compare.
    return unicodedata.normalize("NFKC", out)


def _arabic_payslip(factory) -> str:
    run, item = load_run_item(factory)
    now = datetime.now(timezone.utc)
    pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), now, language="ar")
    assert pdf.startswith(b"%PDF")
    return _printed_text(pdf)


def test_printed_payslip_names_the_currency_in_the_amount_in_words(factory):
    """The words line stands alone on the sheet, so the currency has to be inside it.

    It printed «فقط ستة آلاف وسبعمائة لا غير» and «陆仟柒佰整»: no pound anywhere on a paper an employee hands to a bank
    (Main's render of the real sheet, 10 Dec 2026). The English line already said "Only ... Egyptian Pounds".
    """
    text = _arabic_payslip(factory)
    _run, item = load_run_item(factory)
    words_ar, words_zh = currency_words(item.net_pay, unit=True)
    squashed = text.replace(" ", "").replace("\n", "")
    assert words_zh in squashed, 'the Chinese line must name the currency'
    assert "جنيه" in text, 'the Arabic line must name the currency'
    assert words_ar.split(" لا غير")[0].split(" و")[0] in unicodedata.normalize("NFKC", text).replace("\n", "")
    # The English sheet is its own paper: its words line must name the currency too.
    run, item = load_run_item(factory)
    english = _printed_text(build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                                              datetime.now(timezone.utc), language="en"))
    assert "Egyptian Pounds" in english


def test_printed_payslip_signature_and_date_are_bilingual_and_built_alike(factory):
    text = _arabic_payslip(factory)
    assert SIGNATURE_ZH in text
    assert DATE_ZH in text
    assert "توقيع الموظف بالاستلام" in text
    assert "التاريخ" in text
    # Two receipt rows, each a label followed by a dotted line of the same length: same shape, same width.
    dotted = [line for line in text.splitlines() if line.count(".") >= 8]
    assert len(dotted) == 2, dotted
    runs = []
    for line in dotted:
        run = max(part for part in line.replace("\t", " ").split(" ") if part.strip(".") == "")
        runs.append(len(run))
    assert runs[0] == runs[1]


def test_printed_payslip_has_no_payment_date_and_no_footer(factory):
    text = _arabic_payslip(factory)
    for removed in ("تاريخ الدفع", "Payment date", "支付日期", "Developed by", "HOnY"):
        assert removed not in text, removed

def test_a_carried_shortfall_prints_no_rounding_gap(factory):
    """Review of 8 Dec 2026, PAY-5: 1,000 earned against a 1,001 deduction held the net at zero and carried 1.

    The page printed a +1 «فرق التقريب» line in the earnings beside the 1 it carried forward, so a pound that does
    not exist appeared on the payslip. A carried shortfall is explained by the carried line, never by rounding.
    """
    from sqlalchemy import select
    from app.models import PayrollItem, PayrollRun
    with factory() as db:
        item = db.scalar(select(PayrollItem))
        item.salary_basis = Decimal("1000")
        item.base_salary = Decimal("1000")
        item.attendance_bonus = Decimal("0")
        item.overtime_hours = Decimal("0")
        item.overtime_amount = Decimal("0")
        item.absence_days = Decimal("0")
        item.absence_deduction = Decimal("1001")
        item.insurance_share = Decimal("0")
        item.net_pay = Decimal("0")
        item.carried_out_amount = Decimal("1")
        run = db.get(PayrollRun, item.payroll_run_id)
        db.commit()
        pdf = build_payslip_pdf(run, item, (Decimal("0"), Decimal("0"), "unpaid"), datetime(2026, 12, 7, 12, 0),
                                language="ar")
    text = _printed_text(pdf)
    assert "فرق التقريب" not in text, text
    assert "مرح" in text, "the carried line must still print"


def test_an_english_payslip_carries_the_latin_name_of_an_employee_entered_in_arabic(factory):
    """Mo, 1 Dec 2026 (through Main, 10 Dec 2026): the Latin spelling appears on the English and Chinese documents.

    The payroll item freezes the name it was paid under, and a Latin snapshot is stored only when HR typed one. The
    payslip spelled the frozen Arabic name on the English sheet; it now spells it through app/ar_translit.
    """
    from app.ar_translit import transliterate

    with factory() as db:
        from sqlalchemy import select

        from app.models import PayrollItem, PayrollRun
        item = db.scalar(select(PayrollItem))
        item.employee_name_snapshot = "منى عبد الرحمن سيد"
        item.employee_name_latin_snapshot = None
        run = db.get(PayrollRun, item.payroll_run_id)
        db.commit()
        pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"), datetime(2026, 12, 7, 12, 0),
                                language="en")
    text = _printed_text(pdf)
    assert transliterate("منى عبد الرحمن سيد") in text, text[:400]
    assert "منى" not in text


def _period_dates(text):
    """The two dates on the period line, in the order the paper shows them."""
    found = [re.findall(r"\d{2}/\d{2}/\d{4}", line) for line in text.splitlines()]
    found = [dates for dates in found if len(dates) == 2]
    assert found, "no period line on the sheet"
    # Every place the sheet prints the period, not only the first: the header and the footer disagreed with each other.
    return found


@pytest.mark.parametrize("language", ["ar", "zh", "en"])
def test_the_printed_period_runs_from_the_older_date_to_the_newer(factory, language):
    """The header read «الفترة: 30/11/2026 إلى 01/11/2026» while the footer of the same sheet read the other way.

    The code was already start-then-end: the Arabic paragraph resolved the two date islands right-to-left and put the
    newer date first on the paper (Main's render, 10 Dec 2026). A period a reader has to work out is a defect on a
    paper an employee keeps.
    """
    from datetime import date

    run, item = load_run_item(factory)
    pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                            datetime.now(timezone.utc), language=language)
    as_date = lambda value: date(*map(int, reversed(value.split("/"))))
    for first, second in _period_dates(_printed_text(pdf)):
        assert as_date(first) < as_date(second), f"{language}: the period printed {first} then {second}"


def test_the_period_survives_the_arabic_direction_resolution(factory):
    """The header is one Arabic paragraph: the two dates came out of the resolver in the opposite order.

    Reading the paper left to right showed «الفترة: 30/11/2026 إلى 01/11/2026» while the footer of the same sheet showed
    the other way (Main's render, 10 Dec 2026). pdftotext splits the broken header across lines, so the paper-level
    check above cannot always see it; this one resolves the header exactly as the sheet does and reads the order back.
    """
    from app.payslip import period_range
    from app.reports import _pdf_cell

    run, _item = load_run_item(factory)
    resolved = _pdf_cell(period_range(run), western=False)
    dates = re.findall(r"\d{2}/\d{2}/\d{4}", resolved)
    assert len(dates) == 2, resolved
    assert dates[0] == run.period_start.strftime("%d/%m/%Y"), f"the header resolved as {dates}"
    assert dates[1] == run.period_end.strftime("%d/%m/%Y"), f"the header resolved as {dates}"


def test_the_register_period_reaches_the_text_layer_start_first(factory):
    """The register printed the period as two dates around an Arabic word, and the PDF text layer read end-then-start.

    The drawing flipped it back, so the paper looked right and every copy or search of the file gave the wrong order -
    the shape that hides itself (reviewer finding through Main, 10 Dec 2026). One isolated run keeps both the same.
    """
    from inspect import getsource

    from app import payroll_register
    from app.print_amounts import period_range
    from app.reports import _pdf_cell

    run, _item = load_run_item(factory)
    resolved = _pdf_cell(period_range(run.period_start, run.period_end), western=False)
    dates = re.findall(r"\d{2}/\d{2}/\d{4}", resolved)
    assert dates == [run.period_start.strftime("%d/%m/%Y"), run.period_end.strftime("%d/%m/%Y")], resolved
    # The register builds its period through that helper: the two dates and an Arabic word between them was the defect.
    assert getsource(payroll_register).count("period_range(run.period_start, run.period_end)") == 2
    assert "%d/%m/%Y')} - {" not in getsource(payroll_register)

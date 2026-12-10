"""The printed payslip, read back out of the real PDF with pdftotext.

Main, 6 Dec 2026 (batch 45 item 5): the approved payslip lines were only ever checked against what the builder was
handed. This module reads what a person holding the paper sees: the Chinese amount in words under the Arabic one,
the bilingual receipt signature and date, two receipt rows built the same way, and nothing that was removed (no
payment date, no footer).
"""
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


def test_printed_payslip_carries_the_chinese_amount_in_words(factory):
    text = _arabic_payslip(factory)
    _run, item = load_run_item(factory)
    # unit=False: the payslip line names no currency inside the words, the same rule the salary certificate follows
    # (Main, 10 Dec 2026). Before this the receipt printed «... وجنيهان لا غير» while the certificate printed
    # «... واثنان لا غير» for the same amount - two styles from one system on two sheets that both go to a bank.
    words_zh = currency_words(item.net_pay, unit=False)[1]
    # pdftotext may separate CJK glyphs with spaces; compare without whitespace.
    assert words_zh in text.replace(" ", "").replace("\n", "")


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

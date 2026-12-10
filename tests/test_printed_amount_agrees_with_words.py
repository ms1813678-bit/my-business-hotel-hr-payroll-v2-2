"""The figure a paper prints and the words beside it must name the same amount.

A word error on a form that is signed and handed over is the one a person is held to in a dispute, so the check has to
read the printed sheet: the number cell and the words cell, compared with each other, not the words function against
itself (Main, 10 Dec 2026).
"""
import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.form_layout import render_form
from app.payslip import build_payslip_pdf
from tests.test_payslip import factory, load_run_item  # noqa: F401

pytestmark = pytest.mark.skipif(__import__("shutil").which("pdftotext") is None,
                                reason="pdftotext is needed to read the printed sheet back")


def _text(pdf: bytes) -> str:
    import subprocess
    import tempfile
    from pathlib import Path

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(pdf)
        path = Path(handle.name)
    try:
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True,
                             encoding="utf-8", check=True).stdout
    finally:
        path.unlink(missing_ok=True)
    return unicodedata.normalize("NFKC", out)


_ONES = {'واحد': 1, 'اثنان': 2, 'اثنتان': 2, 'ثلاثة': 3, 'أربعة': 4, 'خمسة': 5, 'ستة': 6, 'سبعة': 7,
         'ثمانية': 8, 'تسعة': 9}
_TENS = {'عشرون': 20, 'ثلاثون': 30, 'أربعون': 40, 'خمسون': 50, 'ستون': 60, 'سبعون': 70, 'ثمانون': 80, 'تسعون': 90}
_TEENS = {'عشرة': 10, 'أحد': 11, 'إحدى': 11, 'اثنا': 12, 'اثني': 12, 'ثلاثة عشر': 13, 'أربعة عشر': 14,
          'خمسة عشر': 15, 'ستة عشر': 16, 'سبعة عشر': 17, 'ثمانية عشر': 18, 'تسعة عشر': 19}
_HUNDREDS = {'مائة': 100, 'مائتا': 200, 'مائتان': 200, 'ثلاثمائة': 300, 'أربعمائة': 400, 'خمسمائة': 500,
             'ستمائة': 600, 'سبعمائة': 700, 'ثمانمائة': 800, 'تسعمائة': 900}
_SCALES = {'ألف': 1000, 'آلاف': 1000}
# The dual is its own number: ألفان / ألفا are two thousand, not one thousand with a multiplier in front.
_DUALS = {'ألفان': 2000, 'ألفين': 2000, 'ألفا': 2000, 'مائتان': 200}
_CURRENCY = {'جنيه', 'جنيها', 'جنيهًا', 'قرش', 'قرشا', 'قرشًا', 'قروش', 'لا', 'غير', 'فقط', 'و'}


def _read_arabic_amount(words: str) -> int:
    """The figure the printed words name, read from the words alone with this test's own vocabulary."""
    total = 0
    group = 0
    for token in words.replace("\u202b", "").replace("\u202c", "").split():
        token = token.strip('،.,').lstrip('و') or 'و'
        if not token or token in _CURRENCY:
            continue
        if token == 'و':
            continue
        if token in _DUALS:
            group += _DUALS[token]
        elif token in _SCALES:
            group = (group or 1) * _SCALES[token]
            total += group
            group = 0
        elif token in _HUNDREDS:
            group += _HUNDREDS[token]
        elif token in _TENS:
            group += _TENS[token]
        elif token in _TEENS:
            group += _TEENS[token]
        elif token in _ONES:
            group += _ONES[token]
        # Labels and cell captions on the same row are skipped; only the amount vocabulary is counted.
    return total + group


def _words_amount(text: str) -> int:
    """The Arabic words the sheet prints, read back to a figure.

    The words wrap across lines and the cells sit side by side, so the whole sheet is flattened and the run between the
    words label and «لا غير» is the amount in words.
    """
    flat = " ".join(text.split())
    assert "لا غير" in flat, f"no Arabic amount in words on the sheet: {flat[:200]!r}"
    window = flat[:flat.index("لا غير")][-120:]
    return _read_arabic_amount(window)


@pytest.mark.parametrize("amount", [f"{n}.00" for n in (
    # Every hundred, every thousand, and the mixed figures that carry both.
    100, 200, 300, 400, 500, 600, 700, 800, 900,
    1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000,
    1750, 2750, 3750, 4750, 5750, 6750, 7750, 8750, 9750,
    1234, 9999)])
def test_the_advance_form_words_name_the_amount_it_prints(amount):
    from app import forms_advance

    data = forms_advance.AdvanceFormData(
        request_id=12, request_date=date(2026, 12, 1), employee_name="محمد أحمد", employee_code="MY-0001",
        department="Front Office", position="Receptionist", hire_date=date(2024, 1, 1), amount=Decimal(amount),
        basic_salary=Decimal("9000.00"), outstanding=Decimal("0.00"), reason="ظروف عائلية",
        advance_type="regular", installment_amounts=(), first_month=date(2026, 12, 1), last_month=date(2026, 12, 1))
    content = render_form(forms_advance.build_advance_form(data, "ar"), "ar")
    pdf = content[0] if isinstance(content, tuple) else content
    text = _text(pdf)
    printed = int(Decimal(amount))
    assert _words_amount(text) == printed, f"the sheet printed {printed} and the words named {_words_amount(text)}"


def test_the_payslip_words_name_the_net_it_prints(factory):
    run, item = load_run_item(factory)
    pdf = build_payslip_pdf(run, item, (Decimal("0"), item.net_pay, "unpaid"),
                            datetime.now(timezone.utc), language="ar")
    text = _text(pdf)
    from app.print_amounts import printed_pounds

    assert _words_amount(text) == int(printed_pounds(item.net_pay))

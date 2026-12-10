"""One style for an amount in words on every printed document (Main, 10 Dec 2026).

The receipt and the salary certificate printed the same 5,002 two ways: «خمسة آلاف وجنيهان لا غير» on the receipt and
«خمسة آلاف واثنان لا غير» on the certificate, because one caller named the currency inside the words and the other did
not. The sentence around the words names the currency, so the words never do.
"""
import pathlib
from decimal import Decimal

from app.salary_words import currency_words

PRINTERS = ('app/payslip.py', 'app/forms_advance.py', 'app/salary_certificate.py',
            'app/salary_certificate_text.py')


def test_the_currency_name_inside_the_words_is_what_the_two_styles_differed_on():
    assert 'جنيهان' in currency_words(Decimal('5002'))[0]
    assert currency_words(Decimal('5002'), unit=False)[0] == 'خمسة آلاف واثنان لا غير'


def test_no_printer_asks_for_the_currency_name_inside_the_words():
    """Guards the whole family, not one line: a new call without unit=False fails here instead of printing a second
    style on a document that goes to a bank."""
    bare = []
    for name in PRINTERS:
        for line_no, line in enumerate(pathlib.Path(name).read_text(encoding='utf-8').splitlines(), 1):
            if 'currency_words(' in line and 'unit=False' not in line and 'def currency_words' not in line:
                bare.append(f'{name}:{line_no}: {line.strip()}')
    assert bare == [], bare

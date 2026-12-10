"""One style for an amount in words on every printed document (Main, 10 Dec 2026).

The receipt and the salary certificate printed the same 5,002 two ways: «خمسة آلاف وجنيهان لا غير» on the receipt and
«خمسة آلاف واثنان لا غير» on the certificate, because one caller named the currency inside the words and the other did
not. The sentence around the words names the currency, so the words never do.
"""
import pathlib
from decimal import Decimal

from app.salary_words import currency_words

PRINTERS = ('app/payslip.py', 'app/forms_advance.py', 'app/salary_certificate.py',
            'app/salary_certificate_text.py', 'app/salary_words.py')


def test_the_currency_name_inside_the_words_is_what_the_two_styles_differed_on():
    assert 'جنيهان' in currency_words(Decimal('5002'), unit=True)[0]
    assert currency_words(Decimal('5002'), unit=False)[0] == 'خمسة آلاف واثنان لا غير'


def test_the_currency_name_is_off_by_default_so_no_new_caller_can_join_the_old_style():
    """A file list cannot stop a new printing module from joining the wrong side; the default can (Main, 10 Dec 2026)."""
    import inspect
    from app.salary_words import currency_words_en
    assert inspect.signature(currency_words).parameters['unit'].default is False
    assert inspect.signature(currency_words_en).parameters['unit'].default is False


def test_no_document_asks_the_arabic_or_chinese_words_for_the_currency_name():
    """The ar/zh words never carry the currency: the sentence around them names it. The English sentence that is only
    the words asks for it by name, and that is the one place it belongs."""
    bare = []
    for path in pathlib.Path('app').rglob('*.py'):
        for line_no, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if 'currency_words(' in line and 'unit=True' in line:
                bare.append(f'{path}:{line_no}: {line.strip()}')
    assert bare == [], bare

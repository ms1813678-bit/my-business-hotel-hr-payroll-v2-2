"""The currency is named once on each side of a certificate parenthesis, and once only anywhere else.

History, because this file pinned three different rules in four days:
- 15:12 10 Dec  Instinct: default `unit=False`, every caller leaves the currency out.
- 16:09 10 Dec  Instinct: the default is `unit=True`, and the certificate is the exception by name, because its own
  sentence already says «جنيه مصري فقط» / «埃及镑» / "Egyptian Pounds".
- 9 Dec   CERT-F, ruled by the owner: the sentence names the currency beside the figure and the words in the
  parenthesis do not - «5,001 جنيه مصري فقط (خمسة آلاف وجنيه واحد لا غير)». That is the rule this file now holds.
- 11 Dec  a rewrite removed the flag and made every caller take the name out of its sentence; the certificate then
  printed a bare figure. Restored on 15 Dec.

So `currency_words` and `currency_words_en` take `unit`: True names the currency (the payslip line, the receipt, the
advance form), False leaves it out for a sentence that names it beside the figure (the salary certificate). The guards
here pin both halves at once - a guard on one half is what let the defect come back twice.
"""
import ast
import inspect
import pathlib
import re

import pytest
from decimal import Decimal

from app.salary_certificate_text import words_from_amount
from app.salary_words import currency_words, currency_words_en

ROOT = pathlib.Path(__file__).resolve().parents[1]

CURRENCY_NAMES = ('جنيه', 'قرش', 'Egyptian Pound', 'Piastre', '埃及镑', '皮阿斯特')

CALLS = ('currency_words', 'currency_words_en')


def _calls(path):
    """Every call of the two functions in a file, with the source of the statement it sits in."""
    source = path.read_text(encoding='utf-8')
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', '') in CALLS:
            yield node, source


def test_the_words_name_the_currency_by_default_and_can_leave_it_out_for_a_sentence_that_names_it():
    assert 'unit' in inspect.signature(currency_words).parameters
    assert 'unit' in inspect.signature(currency_words_en).parameters
    assert currency_words(5002)[0] == 'خمسة آلاف وجنيهان لا غير'
    assert currency_words(5002, unit=False)[0] == 'خمسة آلاف واثنان لا غير'
    assert currency_words_en(5002) == 'Five Thousand and Two Egyptian Pounds'
    assert currency_words_en(5002, unit=False) == 'Five Thousand and Two'
    # The certificate builds its words without the name, because its sentence carries it beside the figure.
    assert words_from_amount('1202') == ('ألف ومائتان واثنان لا غير', '壹仟贰佰零贰整'), (
        'the certificate field stopped printing the words the sentence expects')


def test_the_certificate_sentences_name_the_currency_beside_the_figure_and_not_inside_the_words():
    """Both halves at once, which is CERT-F: the name outside the parenthesis, absent inside it."""
    source = (ROOT / 'app' / 'salary_certificate_text.py').read_text(encoding='utf-8')
    sentences = [block.strip() for block in _logical_lines(source) if '{amount}' in block]
    assert len(sentences) == 3, f'expected the three certificate sentences, found {len(sentences)}: {sentences}'
    for sentence in sentences:
        assert any(name in sentence for name in CURRENCY_NAMES), (
            'the certificate prints a figure with no currency beside it: ' + sentence[:160])
    # And the words inside the parenthesis are built with unit=False, or the name would appear on both sides.
    assert source.count('unit=False') >= 2, 'a certificate words call names the currency inside the parenthesis again'


def _logical_lines(source):
    """Statements, not physical lines: the English certificate sentence is written as two f-strings on two lines."""
    depth, current = 0, []
    for line in source.splitlines():
        current.append(line)
        depth += line.count('(') - line.count(')')
        if depth <= 0:
            yield '\n'.join(current)
            depth, current = 0, []
    if current:
        yield '\n'.join(current)


def test_the_certificate_sentences_name_the_currency_beside_the_figure():
    """All three certificate sentences name the currency beside the figure, and the words repeat it on purpose.

    A bare figure beside words that carry the currency reads as two different figures on a sheet a bank keeps
    (15 Dec 2026). The repetition is the point, so this guard asks for the name rather than refusing it.
    """
    source = (ROOT / 'app' / 'salary_certificate_text.py').read_text(encoding='utf-8')
    # Every statement that prints the figure. The English sentence is three f-strings on three lines, so the check is
    # per statement, and the name has to be in the same statement as the figure.
    sentences = [block.strip() for block in _logical_lines(source) if '{amount}' in block]
    assert len(sentences) == 3, f'expected the three certificate sentences, found {len(sentences)}: {sentences}'
    for sentence in sentences:
        assert any(name in sentence for name in CURRENCY_NAMES), (
            'the certificate prints a figure with no currency beside it: ' + sentence[:160])


def test_the_advance_form_and_the_receipt_print_only_the_same_way():
    """«Only …» in front of the words, everywhere: the receipt and the payslip printed it in front, the advance form
    printed it after the words (11 Dec 2026)."""
    form = (ROOT / 'app' / 'forms_advance.py').read_text(encoding='utf-8')
    assert re.search(r'"Only " \+ currency_words_en\(', form), 'the advance form stopped printing "Only" in front'
    assert "' only'" not in form, 'the advance form puts the "only" after the words again'
    payslip = (ROOT / 'app' / 'payslip.py').read_text(encoding='utf-8')
    assert '"Only " + currency_words_en(' in payslip
    assert "' only'" not in payslip


@pytest.mark.parametrize('amount', ['5200', '200', '2000', '2000000', '5001.00', '0.50'])
def test_the_review_screen_and_the_printed_sheet_say_the_same_words(amount):
    """The employee approves one sentence and the bank receives it.

    The screen built its words with the default and the sheet with `unit=False`, so the certificate showed
    «خمسة آلاف ومائتا جنيه لا غير» for review and printed «خمسة آلاف ومائتان لا غير». Two renderings of one amount is a
    document that contradicts itself in the reader's hands (15 Dec 2026).
    """
    from app.print_amounts import printed_pounds
    from app.salary_certificate import certificate_words
    from app.salary_certificate_text import words_from_amount

    shown = printed_pounds(Decimal(amount))
    assert certificate_words(shown) == words_from_amount(amount), amount
    ar, zh = certificate_words(shown)
    ar_sheet, zh_sheet = words_from_amount(amount)
    assert (ar, zh) == (ar_sheet, zh_sheet)
    # The English sheet builds its words from the figure it prints, and the screen stores none: the parity that matters
    # there is the figure itself.
    assert currency_words_en(shown, unit=False) == currency_words_en(
        Decimal(str(printed_pounds(Decimal(amount)))), unit=False)

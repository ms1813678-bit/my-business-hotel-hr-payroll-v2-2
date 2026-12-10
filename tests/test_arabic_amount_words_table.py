"""The Arabic amount in words, over every tail a pound figure can carry.

A certificate printed «مائة وجنيهان» for 102 and «خمسة آلاف وجنيهان» for 5,002: the number in digits was right and the
words beside it named a different amount, on a document that goes to a bank (Main, 10 Dec 2026). The two paths that
produced it were the same function doing two jobs - counting a noun and writing a number - so the fix is a table over
every number the job touches, not a patch on the two examples that were reported.

The table is 00..99 in three positions: plain (0..99), hundreds (100..199) and thousands (1000..1099). Each row checks
three things:

* with ``unit=False`` the words carry no currency name at all, because the sentence around them already names it;
* the last two parts are written as a counted number (اثنان, واحد) and never as the currency noun (جنيهان);
* the words add back up to the figure that is printed in digits.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.print_amounts import printed_pounds
from app.salary_words import currency_words

CURRENCY_WORDS = ('جنيه', 'جنيهان', 'جنيهات', 'جنيهًا', 'قرش', 'قرشان', 'قروش', 'قرشًا')

_ONES = {
    'صفر': 0, 'واحد': 1, 'اثنان': 2, 'ثلاثة': 3, 'أربعة': 4, 'خمسة': 5, 'ستة': 6, 'سبعة': 7, 'ثمانية': 8,
    'تسعة': 9, 'عشرة': 10, 'أحد': 1, 'اثنا': 2,
}
_SKIP = set(CURRENCY_WORDS)
_TENS = {'عشرون': 20, 'ثلاثون': 30, 'أربعون': 40, 'خمسون': 50, 'ستون': 60, 'سبعون': 70, 'ثمانون': 80, 'تسعون': 90}
_HUNDREDS = {
    'مائة': 100, 'مائتان': 200, 'ثلاثمائة': 300, 'أربعمائة': 400, 'خمسمائة': 500, 'ستمائة': 600, 'سبعمائة': 700,
    'ثمانمائة': 800, 'تسعمائة': 900,
}
_SCALES = {'ألف': 1, 'ألفان': 2, 'آلاف': None}


def words_to_number(words: str) -> int:
    """The figure the Arabic words name, read back with nothing but the words.

    Deliberately independent of the module under test: its own vocabulary tables, its own addition. The Arabic numbers
    here are additive (خمسة وأربعون is five and forty), so the reader can add every part it knows and refuse the rest.
    """
    total = 0
    group = 0
    for part in words.split(' و'):
        for token in part.split(' '):
            if token in ('لا', 'غير', '') or token in _SKIP:
                continue
            if token == 'عشر':
                group += 10
            elif token in _ONES:
                group += _ONES[token]
            elif token in _TENS:
                group += _TENS[token]
            elif token in _HUNDREDS:
                group += _HUNDREDS[token]
            elif token in _SCALES:
                count = _SCALES[token]
                total += (group if count is None else count) * 1000
                group = 0
            else:
                raise AssertionError(f'the words used a word this reader does not know: {token!r} in {words!r}')
    return total + group


def _table():
    rows = []
    for tail in range(100):
        for figure in (tail, 100 + tail, 1000 + tail):
            rows.append(figure)
    return rows


@pytest.mark.parametrize('figure', _table())
def test_the_words_are_the_number_and_nothing_else(figure):
    amount = Decimal(printed_pounds(Decimal(figure)))
    arabic, _ = currency_words(amount, unit=False)

    assert arabic.endswith(' لا غير')
    for word in CURRENCY_WORDS:
        assert word not in arabic, f'{figure} named a currency in words that must not: {arabic!r}'
    assert words_to_number(arabic) == figure, f'{figure} read back as different words: {arabic!r}'

    # The last two parts are the tail: a counted number, never the dual noun that counts pounds.
    assert 'جنيهان' not in arabic
    if figure % 100 == 1:
        assert 'واحد' in arabic
    if figure % 100 == 2:
        assert 'اثنان' in arabic


@pytest.mark.parametrize(
    'figure, expected',
    [
        (102, 'مائة واثنان لا غير'),
        (202, 'مائتان واثنان لا غير'),
        (1202, 'ألف ومائتان واثنان لا غير'),
        (5002, 'خمسة آلاف واثنان لا غير'),
        (99902, 'تسعة وتسعون ألف وتسعمائة واثنان لا غير'),
        (101, 'مائة وواحد لا غير'),
        (5001, 'خمسة آلاف وواحد لا غير'),
    ],
)
def test_the_reported_figures_print_the_number_that_is_written_beside_them(figure, expected):
    assert currency_words(Decimal(figure), unit=False)[0] == expected


@pytest.mark.parametrize(
    'figure, expected',
    [
        # A noun that comes straight after the numeral keeps the construct form; a two-pound tail has no noun after it,
        # so the head keeps its own ending.
        (200, 'مائتا جنيه لا غير'),
        (1200, 'ألف ومائتا جنيه لا غير'),
        (202, 'مائتان وجنيهان لا غير'),
        (1202, 'ألف ومائتان وجنيهان لا غير'),
        (2, 'جنيهان لا غير'),
        (5002, 'خمسة آلاف وجنيهان لا غير'),
    ],
)
def test_the_named_form_keeps_the_construct_only_where_a_noun_follows(figure, expected):
    assert currency_words(Decimal(figure))[0] == expected


def test_a_piastre_amount_keeps_the_names_that_tell_pounds_from_piastres():
    arabic, _ = currency_words(Decimal('1234.56'), unit=False)
    assert 'جنيهًا' in arabic and 'قرشًا' in arabic
    assert words_to_number(arabic) == 1290  # 1234 pounds + 56 piastres, the two names added as they are read

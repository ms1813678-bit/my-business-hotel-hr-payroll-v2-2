"""The amount in Arabic words must agree with the figure for every shape of number the payslip can print.

7,401 printed «سبعة آلاف وأربعمائة جنيه وجنيه واحد» while 6,391 printed «وواحد وتسعون جنيهًا».
The first is correct Arabic but reads as a legal clause, not as a payslip, so every number whose last two digits are
01 now joins like the rest: «سبعة آلاف وأربعمائة وواحد جنيهًا لا غير». These cases pin the three ranges that decide
the noun - units, compound tens, and hundreds with a remainder of one to nine - so a change in one shape cannot
quietly reshape another.
"""
from decimal import Decimal as D

import pytest

from app.salary_words import currency_words


@pytest.mark.parametrize('amount,expected', [
    # units: 1 is the singular with «واحد», 2 is the dual, 3 to 10 take the plural
    ('1', 'جنيه واحد لا غير'),
    ('2', 'جنيهان لا غير'),
    ('3', 'ثلاثة جنيهات لا غير'),
    ('4', 'أربعة جنيهات لا غير'),
    ('5', 'خمسة جنيهات لا غير'),
    ('6', 'ستة جنيهات لا غير'),
    ('7', 'سبعة جنيهات لا غير'),
    ('8', 'ثمانية جنيهات لا غير'),
    ('9', 'تسعة جنيهات لا غير'),
    # compound tens: eleven and above take the accusative singular
    ('11', 'أحد عشر جنيهًا لا غير'),
    ('12', 'اثنا عشر جنيهًا لا غير'),
    ('19', 'تسعة عشر جنيهًا لا غير'),
    ('20', 'عشرون جنيهًا لا غير'),
    ('21', 'واحد وعشرون جنيهًا لا غير'),
    ('45', 'خمسة وأربعون جنيهًا لا غير'),
    ('99', 'تسعة وتسعون جنيهًا لا غير'),
    # hundreds with a remainder of one to nine: one number, so the noun follows the remainder
    ('101', 'مائة وواحد جنيهًا لا غير'),
    ('203', 'مائتان وثلاثة جنيهات لا غير'),
    ('401', 'أربعمائة وواحد جنيهًا لا غير'),
    ('909', 'تسعمائة وتسعة جنيهات لا غير'),
    # the two figures from the review, and the thousands the payslip actually prints
    ('6391', 'ستة آلاف وثلاثمائة وواحد وتسعون جنيهًا لا غير'),
    ('7401', 'سبعة آلاف وأربعمائة وواحد جنيهًا لا غير'),
    ('1001', 'ألف وواحد جنيهًا لا غير'),
    ('1000001', 'مليون وواحد جنيهًا لا غير'),
])
def test_the_words_agree_with_the_figure(amount, expected):
    # unit=True is asked for by name here: this file is about the noun the number takes, which only the unit form
    # prints. Printed documents leave the currency name out (Main, 10 Dec 2026).
    assert currency_words(D(amount), unit=True)[0] == expected


def test_no_amount_splits_into_a_head_and_a_one_pound_tail():
    """The shape Main rejected: «... جنيه وجنيه واحد». 6,391 must keep the joined accusative it already had."""
    rejected = 'جنيه وجنيه واحد'
    assert rejected not in currency_words(D('6391'), unit=True)[0]
    for pounds in list(range(1, 2001)) + [4001, 5001, 7401, 9001, 12345, 100001, 1000001]:
        words = currency_words(D(pounds), unit=True)[0]
        assert rejected not in words, (pounds, words)


def test_a_sentence_that_names_the_currency_keeps_the_words_whole():
    """unit=False (the default now) is the certificate parenthesis: it drops the currency name, not the number's shape."""
    assert currency_words(D('5001'), unit=False)[0] == 'خمسة آلاف وواحد لا غير'
    assert currency_words(D('7401'), unit=False)[0] == 'سبعة آلاف وأربعمائة وواحد لا غير'

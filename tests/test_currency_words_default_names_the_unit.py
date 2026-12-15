"""An amount in words always names the currency, and there is no way to ask it not to (11 Dec 2026).

This file used to guard a default: `currency_words(amount, unit=True)`, with the certificate passing `unit=False` by
name because its sentence named the currency. The decision on the reviewer's finding removed the choice: 5,002 read
«خمسة آلاف وجنيهان» on the receipt and «خمسة آلاف واثنان» on the certificate, and the certificate without the currency
name is the ambiguous one. So the parameter is gone, and this file holds that: a flag that comes back fails here before
it can print words a bank cannot read.
"""
import inspect
from decimal import Decimal

from app.salary_words import currency_words, currency_words_en


def test_the_words_name_the_currency_by_default_and_the_flag_leaves_it_out():
    """CERT-F (9 Dec 2026): the default names the currency; `unit=False` is for a sentence that names it beside the
    figure, which is the salary certificate and nothing else."""
    assert "unit" in inspect.signature(currency_words).parameters
    assert "unit" in inspect.signature(currency_words_en).parameters
    arabic, chinese = currency_words(Decimal("1500"))
    assert "جنيه" in arabic and "埃及镑" in chinese
    assert "Egyptian Pounds" in currency_words_en(Decimal("1500"))
    unnamed_arabic, unnamed_chinese = currency_words(Decimal("1500"), unit=False)
    assert "جنيه" not in unnamed_arabic and "埃及镑" not in unnamed_chinese
    assert "Egyptian Pounds" not in currency_words_en(Decimal("1500"), unit=False)


def test_the_two_pound_tail_names_the_currency_it_counts():
    """The figure that read two ways on two papers: the certificate printed «واثنان» where the receipt printed «وجنيهان»."""
    assert currency_words(Decimal("5002"))[0] == "خمسة آلاف وجنيهان لا غير"
    assert currency_words_en(Decimal("5002")) == "Five Thousand and Two Egyptian Pounds"

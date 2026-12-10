"""The words name the currency unless the caller says the sentence around them already does.

`currency_words(amount, unit=True)` is the guard: every current caller passes `unit=` by name, so the default protects
the next caller - the one who forgets prints a complete sentence instead of words a bank cannot read. A default is only
a guard while a test holds it (Main, 10 Dec 2026).
"""
import inspect
from decimal import Decimal

from app.salary_words import currency_words, currency_words_en


def test_the_default_is_the_complete_form():
    assert inspect.signature(currency_words).parameters["unit"].default is True
    assert inspect.signature(currency_words_en).parameters["unit"].default is True


def test_the_default_names_the_currency():
    arabic, chinese = currency_words(Decimal("1500.00"))
    assert "جنيه" in arabic and "埃及镑" in chinese
    assert (arabic, chinese) == currency_words(Decimal("1500.00"), unit=True)
    assert currency_words(Decimal("1500.00"), unit=False) != (arabic, chinese)
    assert "Egyptian Pound" in currency_words_en(Decimal("1500.00"))
    assert "Egyptian Pound" not in currency_words_en(Decimal("1500.00"), unit=False)

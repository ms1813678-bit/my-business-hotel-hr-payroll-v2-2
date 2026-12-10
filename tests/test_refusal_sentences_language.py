"""A refusal prints in the language of the page it lands on (Main, 10 Dec 2026).

The termination and monthly-earning pages answered in Arabic on the English and Chinese screens: the page was English
and the refusal underneath it was Arabic. The sentences stay authored in Arabic and are localized when shown; the
engine's own words stay underneath as the detail.
"""
import re

import pytest

from app.leave_month_earning_routes import REFUSAL_SENTENCES, refusal_message
from app.leave_termination_routes import refusal_text

ARABIC = re.compile(r'[\u0600-\u06ff]')


@pytest.mark.parametrize('marker', [marker for marker, _sentence in REFUSAL_SENTENCES])
def test_every_mapped_refusal_prints_without_arabic_on_an_english_or_chinese_page(marker):
    for language in ('en', 'zh'):
        _status, message = refusal_message(ValueError(marker), language)
        assert message.strip(), (language, marker)
        assert not ARABIC.search(message), (language, message)


def test_the_unmapped_refusal_and_the_database_refusal_also_localize():
    for language in ('en', 'zh'):
        _status, message = refusal_message(ValueError('Manual opening receipt is stale.'), language)
        assert not ARABIC.search(message), message
        assert 'Manual opening receipt is stale.' in message      # the engine's own words stay underneath
        _status, message = refusal_message(ValueError(''), language)
        assert not ARABIC.search(message), message


def test_the_arabic_page_still_reads_arabic():
    _status, message = refusal_message(ValueError('Resolved source required.'), 'ar')
    assert ARABIC.search(message)


def test_the_termination_refusal_names_the_person_and_the_day_in_the_page_language():
    class Employee:
        code = 'E-7'
    exc = ValueError('employee 12, day 2026-11-30 is outside the service period')
    for language in ('en', 'zh'):
        sentence, detail = refusal_text(exc, Employee(), language)
        assert not ARABIC.search(sentence), sentence
        assert '12' in sentence and '2026-11-30' in sentence
        assert detail == str(exc)
    arabic, _detail = refusal_text(exc, Employee(), 'ar')
    assert ARABIC.search(arabic)

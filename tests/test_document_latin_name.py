"""An English or Chinese document never carries the Arabic spelling (10 Dec 2026)."""
import re
from types import SimpleNamespace

import pytest

from app.ar_translit import LatinNameRequired, document_person_name, latin_spelling
from app.salary_certificate_text import paragraphs

ARABIC = re.compile(r'[\u0600-\u06ff]')


def item(name, latin=None):
    return SimpleNamespace(employee_name_snapshot=name, employee_name_latin_snapshot=latin)


def test_the_generator_spells_an_arabic_name_on_an_english_sheet():
    assert not ARABIC.search(document_person_name(item('محمد سعيد'), 'en'))
    assert document_person_name(item('محمد سعيد'), 'en').startswith('Moh')


def test_what_hr_typed_wins_over_the_generator():
    assert document_person_name(item('محمد سعيد', 'Mohamed Saeed'), 'en') == 'Mohamed Saeed'


def test_an_arabic_sheet_keeps_the_arabic_name():
    assert document_person_name(item('محمد سعيد', 'Mohamed Saeed'), 'ar') == 'محمد سعيد'


def test_a_name_with_nothing_to_spell_stops_the_document():
    with pytest.raises(LatinNameRequired):
        document_person_name(item('—'), 'zh')


def test_a_latin_name_typed_in_the_arabic_box_is_already_latin():
    assert latin_spelling('Ahmed Ali') == 'Ahmed Ali'


def certificate_values(**over):
    values = dict(employee_name='محمد سعيد', national_id='29001011201234', id_kind='national',
                  start_date='2024-01-01', date='2026-12-10', salary='5000', salary_words_ar='',
                  salary_words_zh='', latin_name='', bank_ar='بنك القاهرة', bank_zh='开罗银行')
    values.update(over)
    return values


def test_the_english_sheet_prints_the_generated_name_not_the_arabic_one():
    _ar, _zh, en = paragraphs(certificate_values())
    assert not any(ARABIC.search(line) for line in en), en
    assert any('Moh' in line for line in en), en


def test_the_chinese_sheet_prints_the_stored_name_not_the_generated_one():
    """The Latin spelling belongs to the English sheet only (decision of 5 Dec 2026).

    The code had reversed it and the Chinese sentence carried the generated Latin spelling instead of the name on the
    record. The stored name prints as it is; the generated spelling does not enter this block.
    """
    _ar, zh, _en = paragraphs(certificate_values())
    assert any('محمد سعيد' in line for line in zh), zh
    assert not any('Moh' in line for line in zh), zh


def test_the_english_sheet_refuses_when_there_is_no_latin_name_to_print():
    with pytest.raises(LatinNameRequired):
        paragraphs(certificate_values(employee_name='—', latin_name=''))


def test_the_arabic_sheet_still_prints_the_arabic_name():
    ar, _zh, _en = paragraphs(certificate_values())
    assert any('محمد سعيد' in line for line in ar)

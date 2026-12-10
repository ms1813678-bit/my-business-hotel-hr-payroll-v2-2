"""The Chinese block names the employee in Latin with the Arabic beside it, so a wrong spelling is caught.

The Latin spelling is generated from the Arabic name, and the generator gets it wrong (Marwa came out as Marua). Mo
delegated the choice on 10 Dec 2026 9:01 pm («انت اختار»); Instinct chose option 2 the same evening: the Chinese block
prints `Marwa Mohamed (مروة محمد)`. The Arabic on the same line lets whoever prints the certificate catch a bad
spelling before it reaches the bank. The English block keeps the Latin spelling alone.
"""
from app.salary_certificate_text import paragraphs

VALUES = {
    "employee_name": "مروة محمد",
    "latin_name": "Marwa Mohamed",
    "national_id": "29001011234567",
    "id_kind": "national",
    "bank_ar": "بنك تجريبي",
    "bank_zh": "示例银行",
    "salary": "6000.00",
    "start_date": "2024-01-01",
    "date": "2026-12-09",
}


def _lines():
    arabic, chinese, english = paragraphs(dict(VALUES))
    return arabic, chinese, english


def test_the_chinese_block_carries_the_latin_name_and_the_arabic_beside_it():
    _arabic, chinese, _english = _lines()
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "Marwa Mohamed (مروة محمد)" in sentence


def test_the_english_block_keeps_the_latin_spelling_alone():
    _arabic, _chinese, english = _lines()
    sentence = next(line for line in english if "This is to certify" in line)
    assert "Marwa Mohamed" in sentence
    assert "مروة محمد" not in sentence


def test_the_arabic_block_keeps_the_arabic_name():
    arabic, _chinese, _english = _lines()
    sentence = next(line for line in arabic if "تشهد إدارة الفندق" in line)
    assert "مروة محمد" in sentence

"""The Chinese block names the employee in the Latin spelling alone, and the English block does the same.

This file used to assert the opposite. The Latin spelling is generated from the Arabic name and the generator gets it
wrong (Marwa came out as Marua), so on 10 Dec 2026 the Chinese block printed `Marwa Mohamed (مروة محمد)` - Mo delegated
the choice that evening («انت اختار») and option 2 was chosen to let whoever prints the certificate catch a bad spelling
against the Arabic beside it. The 11 Dec 2026 review put the rule back: each block is pure in its own language, so Arabic
letters do not belong inside the Chinese sentence. The Arabic block on the same sheet still carries the Arabic name, which
is where the comparison happens now. The assertion below is inverted rather than deleted so the reversal stays visible.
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


def test_the_chinese_block_carries_the_latin_name_and_no_arabic():
    arabic, chinese, _english = _lines()
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "Marwa Mohamed" in sentence
    assert "مروة محمد" not in sentence
    assert not any("\u0600" <= c <= "\u06ff" for line in chinese for c in line), chinese
    # The Arabic name is still on the sheet, in the block that belongs to it.
    assert any("مروة محمد" in line for line in arabic), arabic


def test_the_english_block_keeps_the_latin_spelling_alone():
    _arabic, _chinese, english = _lines()
    sentence = next(line for line in english if "This is to certify" in line)
    assert "Marwa Mohamed" in sentence
    assert "مروة محمد" not in sentence


def test_the_arabic_block_keeps_the_arabic_name():
    arabic, _chinese, _english = _lines()
    sentence = next(line for line in arabic if "تشهد إدارة الفندق" in line)
    assert "مروة محمد" in sentence

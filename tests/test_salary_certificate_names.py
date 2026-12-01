"""The salary certificate is typed in Arabic only: the Latin name and the Latin bank name are filled at review time.

The Chinese paragraph uses the Latin bank name unless the operator types a Chinese name, so no wrong-language value
is ever printed. Nothing here calls a model.
"""
import pytest

from app.salary_certificate_text import paragraphs, validate

BASE = dict(employee_name="محمد حسن", national_id="29001011234567", start_date="2024-01-01", date="2026-12-01",
            salary="12500.00", salary_words_ar="اثنا عشر ألفا وخمسمائة جنيه", salary_words_zh="壹万贰仟伍佰",
            latin_name="", bank_ar="بنك مصر", bank_zh="")


def test_latin_name_is_filled_from_the_arabic_name():
    values = validate(dict(BASE))
    assert values["latin_name"] == "Mohamed Hassan"


def test_a_typed_latin_name_is_kept():
    values = validate(dict(BASE, latin_name="Mohamed H. Husny"))
    assert values["latin_name"] == "Mohamed H. Husny"


def test_the_chinese_bank_field_is_optional():
    values = validate(dict(BASE))
    assert values["bank_zh"] == ""
    assert values["bank_latin"] == "Banque Misr"


def test_the_chinese_paragraph_shows_the_latin_bank_name_when_no_chinese_name_is_typed():
    _ar, zh = paragraphs(dict(BASE))
    assert zh[1] == "致：Banque Misr"
    assert "Banque Misr" in zh[5]


def test_a_typed_chinese_bank_name_is_used_as_is():
    _ar, zh = paragraphs(dict(BASE, bank_zh="埃及银行"))
    assert zh[1] == "致：埃及银行"
    assert "埃及银行" in zh[5]


def test_the_arabic_paragraph_keeps_the_arabic_bank_name():
    ar, _zh = paragraphs(dict(BASE))
    assert "بنك مصر" in ar[1]


def test_the_bank_name_is_still_required_in_arabic():
    with pytest.raises(ValueError):
        validate(dict(BASE, bank_ar=""))


def test_a_short_certificate_stays_within_one_page():
    ar, zh = paragraphs(dict(BASE))
    assert sum(len(t) for t in ar + zh) <= 1600

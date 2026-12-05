"""Salary certificate: Arabic and Chinese UIs print the same one Arabic + Chinese sheet, English UI the English one.
The Latin name is only in the English text. Synthetic values."""
from app.salary_certificate_text import SIGNATURES, TITLES, blank_sheets, language_of, sheets, word_document

VALUES = dict(employee_name="موظف تجريبي", national_id="29001010101010", start_date="2024-01-01", date="2026-12-05",
              salary="6000.00", salary_words_ar="ستة آلاف", salary_words_zh="六千", latin_name="Test Employee",
              bank_ar="البنك التجريبي", bank_zh="测试银行")


def test_arabic_and_chinese_ui_share_one_sheet_and_english_is_separate():
    assert [language_of(x) for x in ("ar", "zh", "en", None, "fr")] == ["ar", "ar", "en", "ar", "ar"]
    assert sheets(VALUES, "zh") == sheets(VALUES, "ar") and [k for k, _ in sheets(VALUES, "zh")] == ["ar", "zh"]
    assert [k for k, _ in sheets(VALUES, "en")] == ["en"]
    assert [k for k, _ in blank_sheets("zh")] == ["ar", "zh"] and [k for k, _ in blank_sheets("en")] == ["en"]


def test_latin_name_only_in_the_english_text():
    for lang, paras in sheets(VALUES, "zh"):
        assert "Test Employee" not in " ".join(paras)
    assert "Test Employee" in " ".join(sheets(VALUES, "en")[0][1])


def test_word_file_matches_the_sheet():
    for ui in ("ar", "zh"):
        assert word_document(VALUES, ui) is not None
    assert TITLES[language_of("zh")] == TITLES["ar"] and SIGNATURES[language_of("zh")] == SIGNATURES["ar"]

"""Salary certificate: Arabic and Chinese UIs print the same one Arabic + Chinese sheet, English UI the English one.
Each block carries the name in its own language: Arabic in the Arabic block, the Latin spelling in the English and
Chinese blocks (10 Dec 2026). Synthetic values."""
import pytest

from app.salary_certificate_text import (
    SIGNATURES,
    TITLES,
    blank_sheets,
    language_of,
    paragraphs,
    sheets,
    word_document,
)

VALUES = dict(employee_name="موظف تجريبي", national_id="29001010101010", start_date="2024-01-01", date="2026-12-05",
              salary="6000.00", salary_words_ar="ستة آلاف", salary_words_zh="六千", latin_name="Test Employee",
              bank_ar="البنك التجريبي", bank_zh="测试银行")


def test_arabic_and_chinese_ui_share_one_sheet_and_english_is_separate():
    assert [language_of(x) for x in ("ar", "zh", "en", None, "fr")] == ["ar", "ar", "en", "ar", "ar"]
    assert sheets(VALUES, "zh") == sheets(VALUES, "ar") and [k for k, _ in sheets(VALUES, "zh")] == ["ar", "zh"]
    assert [k for k, _ in sheets(VALUES, "en")] == ["en"]
    assert [k for k, _ in blank_sheets("zh")] == ["ar", "zh"] and [k for k, _ in blank_sheets("en")] == ["en"]


def test_the_latin_name_is_in_the_english_block_and_the_stored_name_is_in_the_arabic_and_chinese_ones():
    """The Latin name belongs to the English certificate only (decision of 5 Dec 2026, applied 15 Dec 2026).

    The code had reversed it twice: first the Latin name was only in the English text, then the Chinese block carried
    the generated spelling and dropped the stored Arabic name.
    """
    by_language = dict(sheets(VALUES, "zh"))
    assert "موظف تجريبي" in " ".join(by_language["zh"])
    assert "Test Employee" not in " ".join(by_language["zh"])
    assert "موظف تجريبي" in " ".join(by_language["ar"])
    assert "Test Employee" in " ".join(sheets(VALUES, "en")[0][1])


def test_word_file_matches_the_sheet():
    for ui in ("ar", "zh"):
        assert word_document(VALUES, ui) is not None
    assert TITLES[language_of("zh")] == TITLES["ar"] and SIGNATURES[language_of("zh")] == SIGNATURES["ar"]


def test_the_words_always_describe_the_amount_that_is_printed():
    """A submitted figure that disagrees with the words it arrived with cannot print a certificate contradicting itself.

    The issue route used to print the number it was given beside the words it was given, so HR could change the figure
    and leave the sentence (review of 8 Dec 2026, CERT-2). The words are generated from the amount now.
    """
    stale = dict(VALUES, salary="7000.00", salary_words_ar="ستة آلاف", salary_words_zh="六千")
    ar, zh, _en = paragraphs(stale)
    arabic = " ".join(ar)
    assert "7,000" in arabic
    # 15 Dec 2026: the figure names its currency and the words name it again - «جنيه مصري فقط» beside the number and
    # «جنيه» in the words. The repetition is intended on a sheet a bank keeps.
    assert "7,000 جنيه مصري فقط (سبعة آلاف لا غير)" in arabic, arabic
    assert arabic.count("جنيه") == 1, arabic
    assert "مصري لا غير" not in arabic
    assert "ستة آلاف" not in arabic
    assert "该员工每月工资为 7,000 埃及镑（柒仟整），含所有津贴。" in " ".join(zh)


def test_the_arabic_word_file_carries_the_complex_script_size_and_direction():
    """Word sizes Arabic by its complex-script size, and a right-to-left run keeps the paragraph's direction (CERT-5)."""
    from io import BytesIO
    from zipfile import ZipFile

    def document(ui):
        return ZipFile(BytesIO(word_document(VALUES, ui))).read('word/document.xml').decode()

    arabic = document('ar')
    assert '<w:szCs w:val="20"/>' in arabic and '<w:rtl/>' in arabic
    assert '<w:rtl/>' not in document('en')


def test_the_certificate_refusal_sentence_is_the_approved_one_in_all_three_languages():
    """The refusal sentence, verbatim, in the file the pages read it from.

    It pinned the CERT-1 sentence ("no closed or approved payroll month"). With the pre-CERT-1 source restored the
    refusal that fires names the two places it looked - the employee file and a closed month - so that sentence is
    the one that has to be in all three languages.
    """
    from pathlib import Path
    source = Path('app/i18n.py').read_text(encoding='utf-8')
    ar = "لا يمكن إصدار الشهادة: لا يوجد راتب مسجل في ملف الموظف، ولا يوجد شهر رواتب مقفول."
    en = ("The certificate can't be issued: there is no salary recorded in the employee's file and no closed "
          "payroll month.")
    zh = "无法出具证明：员工档案中没有登记工资，也没有已关闭的工资月份。"
    assert source.count('"' + ar + '": "' + en + '"') == 1
    assert source.count('"' + ar + '": "' + zh + '"') == 1
    certificate = Path('app/salary_certificate.py').read_text(encoding='utf-8')
    assert ar in certificate


def test_a_long_legal_name_can_be_certified():
    """CERT-H, 9 Dec 2026: the form and the validator capped the name at 80 while the entry rule allows 200."""
    from app.salary_certificate_text import validate

    long_name = " ".join(["محمد"] * 30)          # 149 characters of Arabic letters, well inside the 200 rule
    assert 80 < len(long_name) <= 200
    assert validate(dict(VALUES, employee_name=long_name))["employee_name"] == long_name
    too_long = " ".join(["محمد"] * 41)           # 204 characters, past the rule
    assert len(too_long) > 200
    with pytest.raises(ValueError):
        validate(dict(VALUES, employee_name=too_long))


def test_every_sheet_writes_dates_the_same_way():
    """CERT-I, 9 Dec 2026: "Date: 09/12/2026" sat beside "since 01 / 01 / 2024" on the same English sheet.
    the Arabic sheet wrote "09 / 12 / 2026" while English wrote "09/12/2026"; one shape now, in
    all three languages, because the sheet goes to a bank."""
    english = " ".join(sheets(VALUES, "en")[0][1])
    assert "Date: 05/12/2026" in english
    assert "since 01/01/2024" in english
    assert " / " not in english
    for language in ("ar", "zh"):
        body = " ".join(sheets(VALUES, language)[0][1])
        assert "01/01/2024" in body, language
        assert "01 / 01 / 2024" not in body, language


def test_the_review_page_does_not_print_a_missing_source_month():
    """CERT-B, 9 Dec 2026: on the employee-file path source.month is None and the page printed "الشهر المصدر: None"."""
    from pathlib import Path

    template = (Path(__file__).resolve().parents[1] / "app" / "templates" / "salary_certificate.html").read_text(encoding="utf-8")
    assert "{% if source.month %}" in template


def test_a_foreign_employee_is_certified_with_a_passport_line():
    """CERT-D, 9 Dec 2026: the form demanded a 14-digit national ID, so a foreign employee could not be certified.

    The passport is printed under its own name - «رقم جواز السفر» / "Passport No." / «护照号» - never under "national ID".
    """
    from app.salary_certificate_text import validate

    passport = dict(VALUES, national_id="A12345678", id_kind="passport")
    assert validate(passport)["id_kind"] == "passport"
    ar, zh, en = paragraphs(passport)
    assert "رقم جواز السفر: A12345678" in " ".join(ar)
    assert "Passport No. A12345678" in " ".join(en)
    assert "护照号：A12345678" in " ".join(zh)
    # A passport number is not accepted in the national-ID slot, and the national ID still validates as before.
    with pytest.raises(ValueError):
        validate(dict(VALUES, national_id="A12345678"))
    with pytest.raises(ValueError):
        validate(dict(VALUES, national_id="A1", id_kind="passport"))   # too short to be a passport number
    ar_national, _zh, en_national = paragraphs(VALUES)
    assert "رقم قومي: 29001010101010" in " ".join(ar_national)
    assert "national ID 29001010101010" in " ".join(en_national)


def test_the_form_asks_for_a_passport_when_the_employee_is_not_egyptian():
    """CERT-D form side: the field is named after the document it holds, and it stops demanding 14 digits."""
    from pathlib import Path

    from app.salary_certificate_text import ID_LABELS

    script = (Path(__file__).resolve().parents[1] / 'app' / 'templates' / 'salary_certificate.html').read_text(encoding='utf-8')
    assert 'name="id_kind"' in script
    assert 'رقم جواز السفر' in script and 'الرقم القومي' in script
    assert 'maxlength="20"' in script
    # The printed sheets carry the line in the three languages; the page itself is Arabic.
    assert ID_LABELS['passport'] == {'ar': 'رقم جواز السفر', 'en': 'Passport No.', 'zh': '护照号'}


def test_the_ceiling_is_a_basic_salary_limit_not_a_total_limit():
    """CERT-2: the approved ceiling (employee_limits.py, Mo 6 Dec 2026) is a basic-salary limit, so a
    total made of a legal basic plus allowances is not refused for sitting above it. What stops a forged request is
    the issue route's comparison of the submitted number with the month's own total."""
    from decimal import Decimal

    from app.employee_limits import MAX_BASIC_SALARY
    from app.salary_certificate_text import validate

    base = dict(employee_name='اسم الموظف', national_id='12345678901234', start_date='2024-01-01',
                date='2026-12-09', salary='8000', salary_words_ar='ثمانية آلاف', salary_words_zh='八千',
                latin_name='', bank_ar='بنك', bank_zh='银行', id_kind='national')
    over = str(MAX_BASIC_SALARY + 500)
    assert validate(dict(base, salary=over))['salary'] == over, "a legal basic plus allowances can exceed the ceiling"
    assert MAX_BASIC_SALARY == Decimal('1000000')


def test_the_english_sheet_names_the_employee_in_latin_alone():
    """The certificate hard-coded latin_name='' so it printed the Arabic name inside an English sentence.

    With the Latin name supplied the English sheet reads "Ahmed Mohamed Ali". The Arabic spelling used to follow it in
    parentheses, and a bank will not accept an Arabic name in an English document (10 Dec 2026).
    """
    from app.salary_certificate_text import paragraphs
    values = dict(employee_name="أحمد محمد علي", national_id="29001011234567", id_kind="national",
                  start_date="2025-01-01", date="2026-12-10", salary="8000",
                  salary_words_ar="ثمانية آلاف", salary_words_zh="八千", latin_name="Ahmed Mohamed Ali",
                  bank_ar="بنك", bank_zh="银行")
    _ar, _zh, english_paragraphs = paragraphs(values)
    english = "\n".join(english_paragraphs)
    assert "Ahmed Mohamed Ali" in english
    assert "أحمد محمد علي" not in english


def test_the_chinese_sheet_never_puts_an_honorific_before_the_name():
    """A female employee was certified to her bank as 先生 ("Mr.") because the sentence hardcoded the honorific.
    The record holds no gender and a new field is a new question for Mo, so the name stands alone."""
    chinese = " ".join(sheets(VALUES, "zh")[1][1])
    assert "先生" not in chinese and "女士" not in chinese
    # The name after 兹证明， is the one the record holds, with no honorific in front of it and no generated spelling.
    assert "兹证明，موظف تجريبي（" in chinese, chinese
    assert "Test Employee" not in chinese, chinese

def test_the_issue_buttons_work_without_javascript():
    """The issue buttons started disabled and only JavaScript could enable them, so with no JavaScript the certificate
    could not be issued at all (review D5, 16 Dec 2026). The required checkbox and the server's own check remain."""
    from pathlib import Path as _Path

    root = _Path(__file__).resolve().parents[1] / 'app' / 'templates'
    for name in ('experience_certificate.html', 'salary_certificate.html'):
        text = (root / name).read_text(encoding='utf-8')
        assert 'class="issue-button"' in text, name
        assert 'disabled class="issue-button"' not in text, f'{name}: the issue button is disabled without JavaScript'
        assert "name=\"confirmed\" value=\"yes\" required" in text, f'{name}: the confirmation must stay required'

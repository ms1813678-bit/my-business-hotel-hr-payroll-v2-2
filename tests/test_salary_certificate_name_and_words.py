"""One certificate carries the employee's name and the amount in words, and both have to be right at the same time.

The real certificate the hotel generated for «سعاد محمود عبد الله» over 1,202 printed "Sad" for the name and
«ألف ومائتا وجنيهان» for the amount: two separate defects landing on one sheet that goes to a bank (Main, 10 Dec 2026).
Each was fixed on its own; this test puts them back on the same sheet, because a fix that only holds when the other
field is untouched is not a fix on a document.
"""
from decimal import Decimal

from app.ar_translit import transliterate
from app.salary_certificate_text import paragraphs
from app.salary_words import currency_words

NAME = "سعاد محمود عبد الله"


def _values(salary: str, arabic_words: str, chinese_words: str) -> dict:
    return dict(employee_name=NAME, national_id="29001010101010", start_date="2024-01-01", date="2026-12-05",
                salary=salary, salary_words_ar=arabic_words, salary_words_zh=chinese_words,
                latin_name=transliterate(NAME), bank_ar="البنك التجريبي", bank_zh="测试银行")


def test_the_arabic_sheet_states_the_amount_in_words_with_no_currency_name_inside_the_parenthesis():
    arabic_words = currency_words(Decimal("1202"), unit=False)[0]
    assert arabic_words == "ألف ومائتان واثنان لا غير"
    arabic, _zh, _en = paragraphs(_values("1202.00", arabic_words, "壹仟贰佰零贰整"))
    page = " ".join(arabic)
    # The real sheet printed «1,202 جنيه مصري فقط (ألف ومائتا وجنيهان لا غير)»: a correct figure beside words that
    # named two pounds as a currency noun and put «مائتا» where no noun follows it.
    assert "1,202 جنيه مصري فقط (ألف ومائتان واثنان لا غير)" in page
    # «مائتا» is a substring of «مائتان», so the check is on the word as it stands, not on the letters.
    assert "جنيهان" not in page and "مائتا " not in page and not page.endswith("مائتا")


def test_the_english_sheet_states_the_latin_name_of_the_same_employee():
    english_words = currency_words(Decimal("1202"), unit=False)
    _ar, _zh, en = paragraphs(_values("1202.00", english_words[0], "壹仟贰佰零贰整"))
    page = " ".join(en)
    assert "Souad Mahmoud Abdullah" in page, page
    assert "Sad" not in page.split()


def test_both_fields_are_right_on_the_same_document():
    arabic_words = currency_words(Decimal("1202"), unit=False)[0]
    values = _values("1202.00", arabic_words, "壹仟贰佰零贰整")
    arabic, _zh, en = paragraphs(values)
    assert "1,202 جنيه مصري فقط (ألف ومائتان واثنان لا غير)" in " ".join(arabic)
    assert "Souad Mahmoud Abdullah" in " ".join(en)
    assert values["latin_name"] == "Souad Mahmoud Abdullah"


def test_the_field_the_cashier_sees_is_the_line_the_sheet_prints_and_cannot_be_edited():
    """The screen filled the words field with the named form while the sheet printed the unnamed one, and the field was
    editable: an edit the sheet ignores. The route now builds both from the same `unit=False` call, and the field is
    read-only so the cashier is not invited to type words the sheet will not use."""
    import pathlib

    route = pathlib.Path("app/salary_certificate.py").read_text(encoding="utf-8")
    assert "currency_words(shown, unit=False)" in route
    assert "currency_words(shown)\n" not in route
    page = pathlib.Path("app/templates/salary_certificate.html").read_text(encoding="utf-8")
    for field in ("salary_words_ar", "salary_words_zh"):
        line = next(line for line in page.splitlines() if f'name="{field}"' in line)
        assert "readonly" in line and "required" not in line, line

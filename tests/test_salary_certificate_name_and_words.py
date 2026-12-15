"""One certificate carries the employee's name and the amount in words, and both have to be right at the same time.

The real certificate the hotel generated for «سعاد محمود عبد الله» over 1,202 printed "Sad" for the name and
«ألف ومائتا وجنيهان» for the amount: two separate defects landing on one sheet that goes to a bank (10 Dec 2026).
Each was fixed on its own; this test puts them back on the same sheet, because a fix that only holds when the other
field is untouched is not a fix on a document.
"""
from decimal import Decimal

from app.ar_translit import transliterate
from app.salary_certificate_text import paragraphs
from app.salary_words import currency_words, currency_words_en

NAME = "سعاد محمود عبد الله"


def _values(salary: str, arabic_words: str, chinese_words: str) -> dict:
    return dict(employee_name=NAME, national_id="29001010101010", start_date="2024-01-01", date="2026-12-05",
                salary=salary, salary_words_ar=arabic_words, salary_words_zh=chinese_words,
                latin_name=transliterate(NAME), bank_ar="البنك التجريبي", bank_zh="测试银行")


def test_the_arabic_sheet_names_the_currency_beside_the_figure_and_not_inside_the_words():
    arabic_words = currency_words(Decimal(1202))[0]
    assert arabic_words == "ألف ومائتان وجنيهان لا غير"
    arabic, _zh, _en = paragraphs(_values("1202.00", arabic_words, "壹仟贰佰零贰整"))
    page = " ".join(arabic)
    # CERT-F (9 Dec 2026): the name stands beside the figure and not inside the parenthesis, so «جنيه» appears once.
    # The words are right too - «مائتان» is the form that stands on its own, «مائتا» only before a noun.
    assert "1,202 جنيه مصري فقط (ألف ومائتان واثنان لا غير)" in page, page
    assert page.count("جنيه") == 1, page
    # «مائتا» is a substring of «مائتان», so the check is on the word as it stands, not on the letters.
    assert "مائتا " not in page and not page.endswith("مائتا")


def test_the_english_sheet_states_the_latin_name_of_the_same_employee():
    english_words = currency_words_en(Decimal(1202))
    assert english_words == "One Thousand Two Hundred and Two Egyptian Pounds"
    _ar, _zh, en = paragraphs(_values("1202.00", currency_words(Decimal(1202))[0], "壹仟贰佰零贰整"))
    page = " ".join(en)
    assert "Souad Mahmoud Abdullah" in page, page
    assert "Sad" not in page.split()
    assert "1,202 Egyptian Pounds only (One Thousand Two Hundred and Two)" in page, page
    assert page.count("Egyptian Pounds") == 1, page


def test_both_fields_are_right_on_the_same_document():
    arabic_words = currency_words(Decimal(1202))[0]
    values = _values("1202.00", arabic_words, "壹仟贰佰零贰整")
    arabic, _zh, en = paragraphs(values)
    assert "1,202 جنيه مصري فقط (ألف ومائتان واثنان لا غير)" in " ".join(arabic)
    assert "Souad Mahmoud Abdullah" in " ".join(en)
    assert values["latin_name"] == "Souad Mahmoud Abdullah"


def test_the_field_the_cashier_sees_is_the_line_the_sheet_prints_and_cannot_be_edited():
    """The screen filled the words field with one form while the sheet printed another, and the field was editable: an
    edit the sheet ignores. The route builds both from the same call, and the field is read-only so the cashier is not
    invited to type words the sheet will not use."""
    import pathlib

    # Behaviour, not the text of the route: the screen's own call and the sheet's own call must return the same words for
    # the same figure. Reading `currency_words(shown)` out of the source made this test fail on a rename while the
    # behaviour was right, and pass while the two calls disagreed (15 Dec 2026).
    from app.print_amounts import printed_pounds
    from app.salary_certificate import certificate_words
    from app.salary_certificate_text import words_from_amount

    for amount in ("1202.00", "5200.00", "2000.00"):
        shown = printed_pounds(Decimal(amount))
        assert certificate_words(shown) == words_from_amount(amount), amount
    page = pathlib.Path("app/templates/salary_certificate.html").read_text(encoding="utf-8")
    for field in ("salary_words_ar", "salary_words_zh"):
        line = next(line for line in page.splitlines() if f'name="{field}"' in line)
        assert "readonly" in line and "required" not in line, line


def test_every_language_prints_the_figure_with_its_currency_beside_it():
    """The whole sentence, in three languages, not the figure alone: this is the shape a bank keeps.

    A reviewer of the printed sheet found «1,202» with no currency beside it on 15 Dec 2026, after the sentence gave its
    currency name up when the words took it. The figure names the currency and the words name it again; the repetition
    is intended. Chinese has no separate word for "only" in an amount - the 整 closing the words carries it.
    """
    arabic_words = currency_words(Decimal(1202))[0]
    arabic, chinese, english = paragraphs(_values("1202.00", arabic_words, "壹仟贰佰零贰整"))
    assert ("ويتقاضى المذكور راتبًا شهريًا قدره 1,202 جنيه مصري فقط (ألف ومائتان واثنان لا غير) شاملًا جميع البدلات."
            in " ".join(arabic))
    assert "该员工每月工资为 1,202 埃及镑（壹仟贰佰零贰整），含所有津贴。" in " ".join(chinese)
    assert ("The employee's monthly salary is 1,202 Egyptian Pounds only "
            "(One Thousand Two Hundred and Two), including all allowances.") in " ".join(english)


def test_the_chinese_block_carries_the_stored_name_and_never_the_latin_spelling():
    """The Latin name belongs to the English certificate only (decision of 5 Dec 2026).

    The code had reversed it: the Chinese block printed the generated Latin spelling and dropped a stored Arabic name.
    A stored name with no Arabic letters is the employee's only real name, so it prints as it is - that is the record,
    not a Latin spelling added to the block.
    """
    arabic_stored = _values("1202.00", currency_words(Decimal(1202))[0], "壹仟贰佰零贰整")
    _ar, chinese, english = paragraphs(arabic_stored)
    assert NAME in " ".join(chinese)
    assert "Souad" not in " ".join(chinese), "the Latin spelling is back in the Chinese block"
    assert "Souad Mahmoud Abdullah" in " ".join(english)

    latin_stored = dict(arabic_stored, employee_name="Souad Mahmoud Abdullah",
                        latin_name="Souad Mahmoud Abdullah")
    _ar, chinese, english = paragraphs(latin_stored)
    assert "Souad Mahmoud Abdullah" in " ".join(chinese), "the only real name on the record was dropped"
    assert "Souad Mahmoud Abdullah" in " ".join(english)

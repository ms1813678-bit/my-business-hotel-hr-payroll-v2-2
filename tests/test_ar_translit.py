"""The built-in Arabic -> Latin spelling and the bank-name lookup: deterministic, offline, no model involved."""
import re

from app.ar_translit import transliterate
from app.bank_names import bank_latin

LATIN = re.compile(r"^[A-Za-z][A-Za-z' .-]*$")


def test_always_returns_latin_letters():
    for name in ("محمد حسن", "عبد الرحمن", "رباب", "زهراء", "نجيب", "فؤاد", "سيد", "أحمد", "مصطفى كامل"):
        assert LATIN.match(transliterate(name)), name


def test_same_input_gives_the_same_spelling():
    for name in ("عبد الرحمن", "محمد حسن", "فرع المعادي"):
        assert transliterate(name) == transliterate(name)


def test_common_names_use_the_usual_spelling():
    assert transliterate("محمد") == "Mohamed"
    assert transliterate("محمد حسن") == "Mohamed Hassan"
    assert transliterate("رباب") == "Rabab"
    assert transliterate("فؤاد") == "Fouad"
    assert transliterate("نجيب") == "Naguib"


def test_abd_names_join_into_one_word():
    assert transliterate("عبد الرحمن") == "Abdelrahman"
    assert transliterate("عبد الله") == "Abdullah"
    assert transliterate("عبد العزيز") == "Abdelaziz"
    assert transliterate("عبد الرحيم") == "Abdelrahim"


def test_alef_forms_and_taa_marbuta_do_not_change_the_result():
    assert transliterate("أحمد") == transliterate("احمد") == "Ahmed"
    assert transliterate("فاطمة") == transliterate("فاطمه") == "Fatma"


def test_text_without_arabic_letters_gives_empty_text():
    assert transliterate("") == ""
    assert transliterate("   ") == ""
    assert transliterate("Mohamed") == ""


def test_unknown_words_still_come_back_latin():
    spelled = transliterate("خربش")
    assert LATIN.match(spelled) and spelled != "خربش"


def test_bank_names_use_the_documented_english_name():
    assert bank_latin("البنك الأهلي المصري") == "National Bank of Egypt"
    assert bank_latin("بنك مصر") == "Banque Misr"
    assert bank_latin("البنك التجاري الدولي") == "Commercial International Bank"


def test_unlisted_bank_is_spelled_latin_never_left_arabic():
    spelled = bank_latin("بنك الرافدين")
    assert LATIN.match(spelled)
    assert bank_latin("") == ""


def test_no_chinese_bank_name_is_invented():
    """A Chinese bank name is only ever what the operator types; the lookup never makes one up."""
    for arabic in ("بنك مصر", "البنك الأهلي المصري", "بنك الرافدين"):
        assert not re.search(r"[\u4e00-\u9fff]", bank_latin(arabic))

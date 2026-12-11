"""The Latin spelling of common Egyptian names, and the stored spelling winning over the generator.

10 Dec 2026, from the Muse review: the generator printed «سعاد» as "Sad" on a salary certificate and a bank
receipt, and got five more of thirty common names wrong. Two things are pinned here: the common names spell the way the
hotel's documents must, and a Latin name HR typed always beats the generator, so a name this list still gets wrong can be
fixed without touching the code.
"""
from types import SimpleNamespace

import pytest

from app.ar_translit import latin_name, transliterate

# Thirty names a hotel in Egypt meets every week, with the spelling its documents must carry.
EXPECTED = {
    "محمد": "Mohamed", "احمد": "Ahmed", "محمود": "Mahmoud", "مصطفى": "Mostafa", "علي": "Ali",
    "حسن": "Hassan", "حسين": "Hussein", "ابراهيم": "Ibrahim", "يوسف": "Youssef", "خالد": "Khaled",
    "سعاد": "Souad", "عبدالله": "Abdullah", "اسلام": "Islam", "عمرو": "Amr", "اشرف": "Ashraf",
    "مروه": "Marwa", "فاطمة": "Fatma", "مريم": "Mariam", "نورا": "Nora", "هبة": "Heba",
    "اسماء": "Asmaa", "ايمان": "Eman", "زينب": "Zeinab", "ياسمين": "Yasmin", "رانيا": "Rania",
    "شيماء": "Shaimaa", "نجلاء": "Naglaa", "وليد": "Waleed", "طارق": "Tarek", "كريم": "Karim",
}


@pytest.mark.parametrize("arabic,latin", sorted(EXPECTED.items()))
def test_a_common_egyptian_name_spells_the_way_the_documents_need(arabic, latin):
    assert transliterate(arabic) == latin


def test_a_full_name_spells_each_word():
    assert transliterate("سعاد عبدالله") == "Souad Abdullah"


def test_a_stored_latin_name_always_beats_the_generator():
    """The owner's escape hatch: a name this list still gets wrong is fixed by typing the Latin spelling, not by
    editing the code."""
    employee = SimpleNamespace(full_name="سعاد محمود", full_name_latin="Souad Mahmoud")
    assert latin_name(employee) == "Souad Mahmoud"


def test_with_no_stored_spelling_the_generator_names_the_person():
    employee = SimpleNamespace(full_name="سعاد محمود", full_name_latin="")
    assert latin_name(employee) == "Souad Mahmoud"


# The five the generator still spelled wrong with the name written properly (10 Dec 2026): Marua, Ihia, Tah,
# Amana and Ataf printed on documents. Word corrections, not a wider dictionary.
CORRECTED_TODAY = {
    "مروة": "Marwa", "يحيى": "Yehia", "طه": "Taha", "آمنة": "Amna", "عاطف": "Atef",
}


@pytest.mark.parametrize("arabic,latin", sorted(CORRECTED_TODAY.items()))
def test_the_corrected_spellings_hold(arabic, latin):
    assert transliterate(arabic) == latin


def test_the_corrections_reach_a_full_name():
    assert transliterate("إسلام عاطف") == "Islam Atef"
    assert transliterate("مروة يحيى") == "Marwa Yehia"


# The batch added on 11 Dec 2026, each with the spelling the letter rules produced before it existed. A name whose
# rules already spelled it right is not here: the list earns its place by fixing a name, not by covering one.
FIXED_BY_THE_BATCH = {
    "شروق": ("Shorouk", "Sharuq"), "نعمة": ("Neama", "Nama"), "صبري": ("Sabry", "Sabary"),
    "قنديل": ("Qandil", "Qanadil"), "هلال": ("Helal", "Halal"), "سليمان": ("Soliman", "Saliman"),
    "عبدالرحيم": ("Abdelrahim", "Abadalarahim"), "سيف": ("Seif", "Sif"), "ياسين": ("Yassin", "Iasin"),
    "حاتم": ("Hatem", "Hatam"), "معتز": ("Moataz", "Mataz"), "بدر": ("Badr", "Badar"),
    "وجدي": ("Wagdy", "Wagady"), "منير": ("Mounir", "Manir"), "حلمي": ("Helmy", "Halamy"),
    "عزمي": ("Azmy", "Azamy"), "طلعت": ("Talaat", "Talat"), "مروان": ("Marwan", "Maruan"),
    "ميرنا": ("Mirna", "Mirana"), "أمنية": ("Omnia", "Amania"), "رقية": ("Rokia", "Raqia"),
    "هاجر": ("Hager", "Hagar"), "وسام": ("Wessam", "Wasam"), "أدهم": ("Adham", "Adaham"),
    "تيمور": ("Taimour", "Timur"), "يعقوب": ("Yacoub", "Iaqub"), "عبدالغني": ("Abdelghany", "Abadalaghany"),
    "عبدالوهاب": ("Abdelwahab", "Abadaluhab"), "سنية": ("Saneya", "Sania"), "فتحية": ("Fathia", "Fatahia"),
    "نوال": ("Nawal", "Nual"), "سعدية": ("Saadia", "Sadia"), "زكي": ("Zaki", "Zaky"),
    "شاكر": ("Shaker", "Shakar"), "علياء": ("Aliaa", "Alia"), "سامح": ("Sameh", "Samah"),
    "حازم": ("Hazem", "Hazam"), "حسام": ("Hossam", "Hasam"), "نادر": ("Nader", "Nadar"),
    "ممدوح": ("Mamdouh", "Mamaduh"), "سامر": ("Samer", "Samar"),
}


@pytest.mark.parametrize("arabic", sorted(FIXED_BY_THE_BATCH))
def test_the_added_names_spell_the_way_a_bank_reads_them(arabic):
    wanted, rules_said = FIXED_BY_THE_BATCH[arabic]
    assert transliterate(arabic) == wanted, f'{arabic} spells {transliterate(arabic)!r}, the sheet needs {wanted!r}'
    # The entry earns its place: the letter rules still print the other spelling, so removing it puts that back.
    from app.ar_translit import _word
    assert _word(arabic) == rules_said, (
        f'the rules now spell {arabic} as {_word(arabic)!r}, not {rules_said!r}: the dictionary entry is dead weight')


def test_a_name_outside_the_dictionary_is_spelled_not_cut():
    """A name nobody listed still comes out as Latin letters a person can read, never empty and never part Arabic."""
    for name in ("زهيرة", "مرقصة", "أبوفاس", "شمقمق"):
        spelled = transliterate(name)
        assert spelled and spelled[0].isupper(), (name, spelled)
        assert spelled.isascii() and spelled.replace(" ", "").isalpha(), (name, spelled)
        assert len(spelled) >= 3, (name, spelled)

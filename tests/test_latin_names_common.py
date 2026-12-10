"""The Latin spelling of common Egyptian names, and the stored spelling winning over the generator.

Main, 10 Dec 2026, from the Muse review: the generator printed «سعاد» as "Sad" on a salary certificate and a bank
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


# The five the generator still spelled wrong with the name written properly (Main, 10 Dec 2026): Marua, Ihia, Tah,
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

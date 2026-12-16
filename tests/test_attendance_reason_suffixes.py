"""A code that carries a date and parameters still reads as its sentence, in every language.

The HR user pressed "create the reconciliation draft" and the screen answered with
``security_roster_shift_count_invalid:2026-12-01:expected_at_least=2:actual=0`` in Arabic, so the month could not be
created and the message named nothing the user could act on. The sentence existed in all three languages; only the
suffix stripping was limited to a hand-kept tuple that did not include the security codes (10 Dec 2026).

The test runs over every code in the map rather than the six that were reported, so the next code added with a suffix
is covered without anyone remembering this file.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from app.attendance_reasons import REASONS, UNFILLED_REASON_TEXT, attendance_reason, format_reason, issue_reason, reason_text

LANGUAGES = ("ar", "en", "zh")


@pytest.mark.parametrize("code", sorted(REASONS))
def test_a_code_with_a_suffix_reads_as_its_sentence(code):
    stored = f"{code}:2026-12-01:expected_at_least=2:actual=0"
    for language in LANGUAGES:
        expected = REASONS[code][LANGUAGES.index(language)]
        shown = attendance_reason(ValueError(stored), language)
        if "{" in expected:
            # A sentence that fills in its own month and date is covered by its own test below.
            assert shown and "{" not in shown and "}" not in shown, (code, language, shown)
            continue
        assert shown == expected, (code, language, shown)
        if " " not in code:
            # A key that is itself an English sentence (a message stored as text) necessarily appears inside its own
            # English reading; only a machine code has to be absent from the sentence shown.
            assert code not in shown, (code, language, shown)
        assert "2026-12-01" not in shown


def test_the_reported_code_reads_as_the_sentence_the_user_can_act_on():
    shown = attendance_reason(
        ValueError("security_roster_shift_count_invalid:2026-12-01:expected_at_least=2:actual=0"), "ar")
    assert shown == "عدد ورديات الأمن غير صالح لعدد الحراس."


def test_a_suffix_is_not_stripped_off_a_code_no_map_knows():
    """Stripping a head we do not know would invent a code; an unknown string is left whole for the caller."""
    assert attendance_reason(ValueError("some_future_code:detail"), "ar") is None


def test_the_months_page_shows_a_count_not_the_word_none():
    source = pathlib.Path("app/templates/attendance_months.html").read_text(encoding="utf-8")
    assert "{{ month.unrepresented_employee_days }}" not in source, "a NULL count printed the word None on an Arabic page"
    guarded = re.search(r"\{\{ month\.unrepresented_employee_days[^}]*\}\}", source)
    assert guarded and "0" in guarded.group(0), guarded.group(0) if guarded else "the count is not on the page"

def test_a_note_reads_with_the_date_and_the_name_it_belongs_to():
    """The sentence is written from the issue's own values, in the language of the screen."""
    issue = {"code": "missing_date_for_guard", "reason": "missing_date_for_guard",
             "params": {"date": "02/12/2026", "employee": "Yasser"}}
    for language in LANGUAGES:
        shown = issue_reason(issue, language)
        assert "02/12/2026" in shown and "Yasser" in shown, (language, shown)
        assert "{" not in shown and "}" not in shown, (language, shown)
    assert "05/12/2026" in format_reason("missing_date_in_the_month", "ar", date="05/12/2026")


def test_a_note_drawn_without_its_values_is_a_sentence_never_a_template():
    """The screen is handed a sentence, not `{date}`: an unfilled note is replaced by one the owner can act on.

    This is the path the approval page took: it drew the stored code through the filter, and the filter returned the
    sentence with its fields still in it (16 Dec 2026).
    """
    for code, entry in REASONS.items():
        if not any("{" in text for text in entry):
            continue
        for language in LANGUAGES:
            shown = reason_text(code, language)
            assert "{" not in shown and "}" not in shown, (code, language, shown)
            assert shown == UNFILLED_REASON_TEXT[language], (code, language, shown)

# Every sentence that carries a field names the values it needs here, so a new one cannot enter the catalogue without a
# caller that fills it: without this, the page silently falls back to the general sentence instead of saying the date
# and the guard's name (parent's call, 16 Dec 2026).
FILLERS = {
    "security_roster_month_mismatch": {"month": "2026-12", "date": "05/01/2027"},
    "missing_date_for_guard": {"date": "02/12/2026", "employee": "Yasser"},
    "missing_date_in_the_month": {"date": "05/12/2026"},
}


def test_every_sentence_with_a_field_has_a_registered_filler():
    with_fields = {code for code, entry in REASONS.items() if any("{" in text for text in entry)}
    assert set(FILLERS) == with_fields, (
        "a sentence with a field and no filler would reach the owner as the general sentence",
        sorted(with_fields - set(FILLERS)), sorted(set(FILLERS) - with_fields))


def test_the_registered_filler_names_exactly_the_fields_the_sentence_needs():
    for code, params in FILLERS.items():
        fields = set()
        for text in REASONS[code]:
            fields |= set(re.findall(r"\{([a-z_][a-z0-9_]*)\}", text))
        assert fields == set(params), (code, sorted(fields), sorted(params))


@pytest.mark.parametrize("code", sorted(FILLERS))
def test_a_registered_filler_fills_its_sentence_in_every_language(code):
    for language in LANGUAGES:
        shown = format_reason(code, language, **FILLERS[code])
        assert "{" not in shown and "}" not in shown, (code, language, shown)
        assert shown != UNFILLED_REASON_TEXT[language], (code, language, shown)
        # The screens read an issue through issue_reason, so the same values must travel that way and read the same.
        assert issue_reason({"code": code, "reason": code, "params": FILLERS[code]}, language) == shown

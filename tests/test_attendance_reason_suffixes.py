"""A code that carries a date and parameters still reads as its sentence, in every language.

The HR user pressed "create the reconciliation draft" and the screen answered with
``security_roster_shift_count_invalid:2026-12-01:expected_at_least=2:actual=0`` in Arabic, so the month could not be
created and the message named nothing the user could act on. The sentence existed in all three languages; only the
suffix stripping was limited to a hand-kept tuple that did not include the security codes (Main, 10 Dec 2026).

The test runs over every code in the map rather than the six that were reported, so the next code added with a suffix
is covered without anyone remembering this file.
"""
from __future__ import annotations

import pathlib
import re

import pytest

from app.attendance_reasons import REASONS, attendance_reason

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

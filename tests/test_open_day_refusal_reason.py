"""A refused day decision says which rule refused it, and the refusal is in the log.

The route caught ValueError/SQLAlchemyError/BadZipFile/OSError and answered `?error=resolve`: the page said "could not
save the decision" and the log said nothing, so a missing reason read the same as a closed month (Claude/ChatGPT
review, 11 Dec 2026). Each known refusal now reaches the page with its own code, and the exception is logged.
"""
import pathlib

import pytest

from app.i18n import EN, ZH
from app.open_day_refusal import resolve_refusal_code as _resolve_refusal_code

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / 'app' / 'templates' / 'leave_departments.html'

CODES = ("resolve_code", "resolve_reason", "resolve_closed", "resolve_rest", "resolve_times", "resolve_blocked")


@pytest.mark.parametrize("message,code", [
    ("A register code is required.", "resolve_code"),
    ("A reason is required.", "resolve_reason"),
    ("The day is not open.", "resolve_closed"),
    ("The month is closed or approved.", "resolve_closed"),
    ("The rest-day decisions apply to a rest day only.", "resolve_rest"),
    ("A present day needs a clock in and a clock out.", "resolve_times"),
    ("Register blocked: overlap,no_service", "resolve_blocked"),
    ("some database error", "resolve"),
])
def test_each_rule_reaches_the_page_with_its_own_code(message, code):
    assert _resolve_refusal_code(ValueError(message)) == code


def test_the_page_has_a_sentence_for_every_code():
    source = TEMPLATE.read_text(encoding='utf-8')
    for code in CODES:
        assert f'error == "{code}"' in source, code


def test_every_sentence_is_answered_in_english_and_chinese():
    import re
    source = TEMPLATE.read_text(encoding='utf-8')
    for code in CODES:
        match = re.search('error == "' + code + '" %}(.*?)(?:{% elif|</section>)', source, re.DOTALL)
        assert match, code
        sentence = match.group(1).strip()
        assert EN.get(sentence), f'{code} has no English sentence'
        assert ZH.get(sentence), f'{code} has no Chinese sentence'

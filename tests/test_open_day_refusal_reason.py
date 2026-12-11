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


def test_every_open_day_refusal_sentence_reaches_the_english_and_chinese_pages():
    """The six refusals are the place a person most needs to understand. A branch whose sentence has no translation
    leaves an Arabic paragraph on an English or Chinese page (Mo has three languages on every screen; Main, 11 Dec
    2026).

    The sentences are read from the template itself, so a seventh branch cannot be added without its translation.
    """
    import pathlib
    import re

    from app.i18n import translate_text

    template = (pathlib.Path(__file__).resolve().parents[1]
                / "app/templates/leave_departments.html").read_text(encoding="utf-8")
    branches = re.findall(r'error == "(resolve_[a-z]+)" %\}(.*?)\{% elif', template, re.DOTALL)
    sentences = {code: text.strip() for code, text in branches}
    assert set(CODES) == set(sentences), (set(CODES) ^ set(sentences))
    arabic = re.compile(r"[\u0600-\u06ff]")
    for code, sentence in sorted(sentences.items()):
        for language in ("en", "zh"):
            shown = translate_text(sentence, language)
            assert shown != sentence, (code, language, "has no translation")
            assert not arabic.search(shown), (code, language, "still carries Arabic letters: " + shown)

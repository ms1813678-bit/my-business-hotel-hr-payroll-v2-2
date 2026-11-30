"""The three window-exception refusals show a plain, single-language reason on the AI approval path."""
import re
import pytest
from app import ai_error_display as d
from app.advance_workflow import WindowExceptionError

MESSAGES = [
    "Only the HR manager and the finance manager may approve a window exception.",
    "A written reason is required for a window exception.",
    "A window exception reason was given without asking for the exception.",
]


@pytest.mark.parametrize("text", MESSAGES)
def test_each_window_exception_refusal_is_mapped_and_pure(text):
    ar = d.known_reason(WindowExceptionError(text), "ar")
    en = d.known_reason(WindowExceptionError(text), "en")
    zh = d.known_reason(WindowExceptionError(text), "zh")
    assert ar and en and zh
    assert re.search(r"[\u0600-\u06FF]", ar) and not re.search(r"[A-Za-z\u4e00-\u9fff]", ar)
    assert not re.search(r"[\u0600-\u06FF\u4e00-\u9fff]", en)
    assert re.search(r"[\u4e00-\u9fff]", zh) and not re.search(r"[A-Za-z\u0600-\u06FF]", zh)


def test_an_unmapped_window_exception_text_shows_nothing():
    assert d.known_reason(WindowExceptionError("some other text"), "ar") is None

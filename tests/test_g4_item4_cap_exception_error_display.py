"""The four cap-exception refusals and the cap-exceeded refusal show a plain, single-language reason on the AI approval path."""
import re
import pytest
from app import ai_error_display as d
from app.advance_workflow import CapExceptionError

MESSAGES = [
    "Only the HR manager and the finance manager may approve a cap exception.",
    "A cap exception applies to a regular advance only.",
    "A written reason is required for a cap exception.",
    "A cap exception reason was given without asking for the exception.",
]


@pytest.mark.parametrize("text", MESSAGES)
def test_each_cap_exception_refusal_is_mapped_and_pure(text):
    ar = d.known_reason(CapExceptionError(text), "ar")
    en = d.known_reason(CapExceptionError(text), "en")
    zh = d.known_reason(CapExceptionError(text), "zh")
    assert ar and en and zh
    assert re.search(r"[\u0600-\u06FF]", ar) and not re.search(r"[A-Za-z\u4e00-\u9fff]", ar)
    assert not re.search(r"[\u0600-\u06FF\u4e00-\u9fff]", en)
    assert re.search(r"[\u4e00-\u9fff]", zh) and not re.search(r"[A-Za-z\u0600-\u06FF]", zh)


def test_cap_exceeded_with_exception_shows_the_numbers():
    text = "A cap exception cannot take the month's advances above 2250.00; already reserved: 500.00."
    assert "2250.00" in d.known_reason(ValueError(text), "en") and "500.00" in d.known_reason(ValueError(text), "zh")
    assert "2250.00" in d.known_reason(ValueError(text), "ar")

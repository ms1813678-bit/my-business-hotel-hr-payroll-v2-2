"""A fingerprint file that blocks the month says which numbers block it (11 Dec 2026).

The registration refused a whole month with one English sentence - "Unresolved original fingerprint evidence blocks
registration." - whenever the saved comparison had not bound a number in the file, and whenever the file held a punch
the parser could not read. The reviewer proved it: a file with every employee's number was refused, and the same file
trimmed to the bound numbers passed. HR stood in front of a month with no employee to look at.

The rule is unchanged - an unbound number still blocks the month - and the refusal now names the numbers and separates
the two reasons. The tests below pin the sentences in the three languages and the two places that raise it.
"""
from pathlib import Path

import pytest

from app.fingerprint_unresolved import UnresolvedFingerprintEvidence, sentences

ROOT = Path(__file__).resolve().parents[1]
ARABIC = "الشهر مش هيتسجل"
ENGLISH = "The month was not registered"
CHINESE = "本月未登记"


def test_the_exception_keeps_the_numbers_once_each_and_sorted():
    exc = UnresolvedFingerprintEvidence(["302", "301", "301", None, ""], ["unreadable_row"])
    assert exc.unbound == ("301", "302")
    assert exc.unreadable == ("unreadable_row",)
    assert isinstance(exc, ValueError), "the routes catch ValueError; the refusal must stay one"


@pytest.mark.parametrize("language,expected", [("ar", ARABIC), ("en", ENGLISH), ("zh", CHINESE)])
def test_each_language_names_the_numbers(language, expected):
    text = " ".join(sentences(UnresolvedFingerprintEvidence(["301", "302"]), language))
    assert expected in text, text
    assert "301" in text and "302" in text, text


def test_the_two_reasons_are_told_apart():
    unbound_only = " ".join(sentences(UnresolvedFingerprintEvidence(["301"]), "en"))
    assert "not bound" in unbound_only
    assert "could not be read" not in unbound_only
    both = " ".join(sentences(UnresolvedFingerprintEvidence(["301"], ["unreadable_row"]), "en"))
    assert "not bound" in both and "could not be read" in both and "unreadable_row" in both


def test_nothing_is_said_when_nothing_is_wrong():
    assert sentences(UnresolvedFingerprintEvidence(), "en") == []


def test_both_register_paths_raise_the_named_refusal():
    """The generic sentence must not come back: it told HR nothing about which employee to open."""
    for name in ("leave_return_register.py", "leave_synthetic_register.py"):
        source = (ROOT / "app" / name).read_text(encoding="utf-8")
        assert "Unresolved original fingerprint evidence blocks registration." not in source, name
        assert "raise UnresolvedFingerprintEvidence(unbound, unreadable)" in source, name
        assert "raw_employee_code" in source, name


def test_the_month_review_route_prints_it_instead_of_the_generic_sentence():
    source = (ROOT / "app" / "leave_month_review_routes.py").read_text(encoding="utf-8")
    assert "UnresolvedFingerprintEvidence" in source
    assert "unresolved_sentences(exc,language)" in source
    assert "failure(exc,request)" in source, "the handler cannot read the page language without the request"

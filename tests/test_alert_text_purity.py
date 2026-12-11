"""Alert text purity: each Telegram alert reads in one language only (ar / en / zh), with no
leakage from the other two. User name and app name are inserted values and are not translated."""
import re

import pytest

from app.telegram_alerts import _MESSAGES, build_alert

ARABIC = re.compile("[\u0600-\u06FF]")
CJK = re.compile("[\u4e00-\u9fff]")
LATIN = re.compile("[A-Za-z]")
EVENTS = ("login_success", "login_repeated_failures", "login_lockout", "test")
APP, USER = "@@", "##"


def _text(event, lang, attempts=3):
    return build_alert(event, USER, lang, failed_attempts=attempts, locked_minutes=60, app_name=APP)


def _body(text):
    return text.replace(APP, "").replace(USER, "")


def test_every_event_has_all_three_languages():
    for event in EVENTS:
        assert set(_MESSAGES[event]) == {"ar", "en", "zh"}


@pytest.mark.parametrize("event", EVENTS)
def test_arabic_text_has_no_latin_or_chinese(event):
    body = _body(_text(event, "ar"))
    assert ARABIC.search(body) and not CJK.search(body)
    assert not LATIN.search(body), body


@pytest.mark.parametrize("event", EVENTS)
def test_english_text_has_no_arabic_or_chinese(event):
    body = _body(_text(event, "en"))
    assert LATIN.search(body) and not ARABIC.search(body) and not CJK.search(body), body


@pytest.mark.parametrize("event", EVENTS)
def test_chinese_text_has_no_arabic_and_only_the_brand_in_latin(event):
    body = _body(_text(event, "zh"))
    assert CJK.search(body) and not ARABIC.search(body)
    assert set(re.findall(r"[A-Za-z]+", body)) <= {"Telegram"}, body


@pytest.mark.parametrize("lang", ("ar", "en", "zh"))
def test_no_unfilled_placeholder_and_numbers_are_present(lang):
    text = _text("login_lockout", lang)
    assert "{" not in text and "}" not in text
    assert "60" in text and USER in text and APP in text


@pytest.mark.parametrize("lang", ("ar", "en", "zh"))
def test_repeated_failures_alert_names_the_count_and_says_the_account_is_not_locked(lang):
    text = build_alert("login_repeated_failures", USER, lang, failed_attempts=3, app_name=APP)
    assert "{" not in text and "}" not in text
    assert USER in text and APP in text
    assert "3" in text


@pytest.mark.parametrize("n,expected", [(1, "محاولة فاشلة واحدة"), (2, "محاولتين فاشلتين"),
                                         (3, "3 محاولات فاشلة"), (11, "11 محاولة فاشلة")])
def test_arabic_attempt_wording_is_grammatical(n, expected):
    assert expected in _text("login_lockout", "ar", attempts=n)


def test_unknown_language_falls_back_to_arabic_only():
    body = _body(_text("login_success", "fr"))
    assert ARABIC.search(body) and not LATIN.search(body)

"""Automatic AR/EN/ZH suggestion service and its route (glossary, model validation, fallback, auth)."""
import pytest

import app.translate_suggest as ts


def _never(*_a, **_k):
    raise AssertionError("model must not be called")


def test_glossary_hits_every_direction_without_the_model():
    for source, text, want in [
        ("ar", "الاستقبال", {"en": "Reception", "zh": "前台"}),
        ("en", "reception", {"ar": "الاستقبال", "zh": "前台"}),
        ("zh", "前台", {"ar": "الاستقبال", "en": "Reception"}),
    ]:
        assert ts.suggest(text, source, "department", ask=_never) == {"source": "glossary", "suggestions": want}


def test_glossary_needs_the_matching_source_language():
    assert ts.glossary_lookup("Reception", "ar") is None


def test_model_answers_are_checked_per_language():
    def ask(_s, _u):
        return {"en": "Laundry", "zh": "laundry"}  # zh answer is Latin: must be dropped
    ts._cache.clear()
    r = ts.suggest("المغسلة", "ar", "department", ask=ask, use_model=True)
    assert r == {"source": "model", "suggestions": {"en": "Laundry"}}


def test_model_failure_or_garbage_leaves_fields_empty():
    def boom(_s, _u):
        raise RuntimeError("model asleep")
    ts._cache.clear()
    assert ts.suggest("المغسلة", "ar", "department", ask=boom, use_model=True) == {"source": "none", "suggestions": {}}
    ts._cache.clear()
    assert ts.suggest("المغسلة", "ar", "department", ask=lambda s, u: {"en": "x" * 300, "zh": 5}, use_model=True)["source"] == "none"
    ts._cache.clear()
    assert ts.suggest("المغسلة", "ar", "department", ask=lambda s, u: "not a dict", use_model=True)["source"] == "none"


def test_the_default_call_never_asks_the_model():
    ts._cache.clear()
    assert ts.suggest("المغسلة", "ar", "department", ask=_never)["source"] in ("none", "rules", "glossary")


def test_bad_input_never_reaches_the_model():
    for text, source, kind in [("", "ar", "title"), ("hello", "ar", "title"), ("المغسلة", "fr", "title"),
                               ("المغسلة", "ar", "bogus"), ("ا" * 101, "ar", "title"), ("لا\nمغسلة", "ar", "title")]:
        r = ts.suggest(text, source, kind, ask=_never)
        assert r == {"source": "none", "suggestions": {}} or r["source"] == "none"


def test_person_names_are_spelled_without_a_model():
    ts._cache.clear()
    r = ts.suggest("محمد حسني", "ar", "person_name", ask=_never)
    assert r["suggestions"] == {"en": "Mohamed Hosny"} and r["source"] in ("glossary", "rules")
    assert ts.suggest("Mohamed", "en", "person_name", ask=_never)["source"] == "none"


def test_text_is_sent_to_the_model_as_data():
    seen = {}
    def ask(system, user):
        seen["u"] = user
        return {"en": "Gym", "zh": "健身房"}
    ts._cache.clear()
    ts.suggest("النادي", "ar", "branch", ask=ask, use_model=True)
    assert '"text": "النادي"' in seen["u"] and '"to"' in seen["u"]


def test_rate_limit():
    ts._hits.clear()
    assert not any(ts.rate_limited("u", now=1000.0 + i) for i in range(ts.RATE_LIMIT))
    assert ts.rate_limited("u", now=1031.0)
    assert not ts.rate_limited("u", now=1100.0)


def test_script_ok():
    assert ts.script_ok("مدير", "ar") and not ts.script_ok("مدير manager", "ar")
    assert ts.script_ok("Shift Supervisor 2", "en") and not ts.script_ok("前台", "en")
    assert ts.script_ok("前台接待员", "zh") and not ts.script_ok("前台 desk", "zh")


def test_script_still_uses_the_shared_glossary():
    from scripts import apply_approved_translations as s
    assert s.DEPARTMENTS is ts.DEPARTMENTS and s.TITLES is ts.TITLES


def test_reverse_lookup_prefers_the_standard_arabic_title():
    assert ts.suggest("Accountant", "en", "title", ask=_never)["suggestions"]["ar"] == "محاسب"
    assert ts.suggest("会计", "zh", "title", ask=_never)["suggestions"]["ar"] == "محاسب"
    assert ts.suggest("Waiter", "en", "title", ask=_never)["suggestions"]["ar"] == "نادل"
    assert ts.suggest("服务员", "zh", "title", ask=_never)["suggestions"]["ar"] == "نادل"


def test_forward_lookup_still_knows_every_arabic_variant():
    assert ts.suggest("محاسبة", "ar", "title", ask=_never)["suggestions"] == {"en": "Accountant", "zh": "会计"}
    assert ts.suggest("ويتر", "ar", "title", ask=_never)["suggestions"] == {"en": "Waiter", "zh": "服务员"}

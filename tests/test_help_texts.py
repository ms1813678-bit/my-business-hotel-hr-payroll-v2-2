"""Item 8ث: help texts exist in AR, EN, ZH together, each language is pure, vocabulary is respected."""
import re
from pathlib import Path

from app import help_texts, i18n

ARABIC = re.compile(r"[\u0600-\u06ff]")
LATIN = re.compile(r"[A-Za-z]")
BAD_AR = ["المرتب", "سنين", "شريحة", "الشريحة", "شرائح", "التسوية النهائية", "عايز", "ازاي", "دلوقتي", "كده"]
ROOT = Path(__file__).resolve().parents[1]


def test_every_text_is_a_complete_triple():
    seen = list(help_texts.iter_triples())
    assert len(seen) > 30
    for triple in seen:
        assert len(triple) == 3 and all(t.strip() for t in triple), triple


def test_arabic_has_arabic_and_translations_have_none():
    for ar, en, zh in help_texts.iter_triples():
        assert ARABIC.search(ar), ar
        assert not ARABIC.search(en), en
        assert not ARABIC.search(zh), zh
        assert ZH_HAS_CJK(zh), zh
        assert LATIN.search(en), en


def ZH_HAS_CJK(text):
    return re.search(r"[\u4e00-\u9fff]", text) is not None


def test_vocabulary_and_no_colloquial_arabic():
    for ar, _en, _zh in help_texts.iter_triples():
        assert not [w for w in BAD_AR if re.search(rf'(?<![\u0600-\u06ff]){w}(?![\u0600-\u06ff])', ar)], ar


def test_no_em_dash_and_no_duplicate_arabic_with_different_meaning():
    by_ar = {}
    for ar, en, zh in help_texts.iter_triples():
        assert "\u2014" not in ar + en + zh
        assert by_ar.setdefault(ar, (en, zh)) == (en, zh), ar


def test_catalogs_are_merged_into_i18n():
    for ar, en, zh in help_texts.iter_triples():
        assert i18n.EN[ar] == en
        assert i18n.ZH[ar] == zh


def test_field_keys_exist_in_the_page_template():
    for page, content in help_texts.PAGE_HELP.items():
        html = (ROOT / "app" / "templates" / f"{page}.html").read_text(encoding="utf-8")
        for name in content.get("fields", {}):
            assert f'name="{name}"' in html, (page, name)


def test_help_for_returns_arabic_only():
    data = help_texts.help_for("advances")
    assert data["intro"] and "amount" in data["fields"]
    assert help_texts.help_for("no-such-page") == {}


# ---- layout 1 rendering (Mo's choice, 30 Nov 19:27) ----
import jinja2  # noqa: E402


def _env():
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(str(ROOT / "app" / "templates")))
    from tests.app_template_env import configured
    configured(env)
    env.globals["field_hint"] = help_texts.field_hint
    env.globals["page_intro"] = help_texts.page_intro
    return env


def _compile(env, name):
    # Page filters are registered by the app at runtime; stub unknown ones for a syntax-only compile.
    for _ in range(40):
        try:
            return env.get_template(name)
        except jinja2.TemplateAssertionError as exc:
            match = re.search(r"No filter named '(\w+)'", str(exc))
            if not match:
                raise
            env.filters[match.group(1)] = lambda value, *a, **k: value
    raise AssertionError(name)


def test_every_help_template_still_compiles_with_hints():
    env = _env()
    for page in help_texts.PAGE_HELP:
        _compile(env, f"{page}.html")


def test_hint_calls_point_to_existing_texts():
    calls = re.compile(r"field_hint\('([^']+)','([^']+)'\)")
    total = 0
    for page in help_texts.PAGE_HELP:
        html = (ROOT / "app" / "templates" / f"{page}.html").read_text(encoding="utf-8")
        for call_page, name in calls.findall(html):
            assert call_page == page
            assert name in help_texts.PAGE_HELP[page]["fields"], (page, name)
            total += 1
    assert total > 100


def test_page_intro_is_added_only_once_and_not_next_to_an_existing_hint_block():
    for page in help_texts.PAGE_HELP:
        html = (ROOT / "app" / "templates" / f"{page}.html").read_text(encoding="utf-8")
        calls = html.count(f"page_intro('{page}')")
        assert calls <= 1, page
        if 'details class="hint"' in html:
            assert calls == 0, page


def test_field_hint_returns_plain_arabic_text_and_page_intro_translates_pure():
    out = help_texts.field_hint("advances", "amount")
    assert out == help_texts.PAGE_HELP["advances"]["fields"]["amount"][0]
    assert help_texts.field_hint("advances", "no-such-field") == ""
    assert help_texts.field_hint("no-page", "x") == ""
    for language in ("en", "zh"):
        html = i18n.translate_html(f'<span class="field-hint">{out}</span>' + str(help_texts.page_intro("advances")), language)
        assert not ARABIC.search(html), (language, html)


# ---- sync screens (30 Nov): pair-device, code, conflicts, incomplete employee, restore refusal ----
SYNC_PAGES = ("sync_device_pair", "sync_device_code", "sync_repair_pending", "sync_now", "sync_status",
              "sync_refused", "sync_conflicts", "sync_incomplete", "sync_restore_refused")


def test_sync_screens_have_help_and_pending_screens_are_merged_into_i18n():
    for page in SYNC_PAGES:
        assert help_texts.help_for(page).get("intro"), page
    for page, content in help_texts.PENDING_SCREEN_HELP.items():
        assert page not in help_texts.PAGE_HELP
        for ar, en, zh in [content["intro"], *content.get("fields", {}).values(), *content.get("disabled", {}).values()]:
            assert i18n.EN[ar] == en and i18n.ZH[ar] == zh


def test_pair_device_help_is_wired_into_both_templates_and_repair_text_names_the_8_digit_code():
    pair = (ROOT / "app" / "templates" / "sync_device_pair.html").read_text(encoding="utf-8")
    assert "page_intro('sync_device_pair')" in pair
    assert "field_hint('sync_device_pair','intended_role')" in pair
    assert "field_hint('sync_device_pair','new_device_id')" in pair
    assert "page_intro('sync_device_code')" in (ROOT / "app" / "templates" / "sync_device_code.html").read_text(encoding="utf-8")
    ar, en, zh = help_texts.PAGE_HELP["sync_repair_pending"]["intro"]
    assert "8" in ar and "8-digit" in en and "8位" in zh


def test_sync_help_uses_the_approved_hr_manager_term():
    text = " ".join(ar for page in SYNC_PAGES for ar in [help_texts.help_for(page)["intro"]])
    assert "مدير الموارد البشرية" in text

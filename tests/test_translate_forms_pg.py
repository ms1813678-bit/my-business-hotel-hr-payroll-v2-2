"""P2: the add/edit forms carry the suggestion hooks and a note in the page's own language.
Real PostgreSQL routes, synthetic data. Mandatory three-language fields stay required."""
import re

import pytest

from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

NOTE = {"ar": "ترجمة تلقائية", "en": "Automatic translation", "zh": "自动翻译"}


def _page(pgapp, path, lang):
    pgapp.cookies.set("my_hr_language", lang)
    return pgapp.get(path)


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_employee_page_forms_have_hooks_and_a_note_in_the_page_language(pgapp, lang):
    _login(pgapp)
    html = _page(pgapp, "/employees", lang).text
    forms = re.findall(r"<form[^>]*>.*?</form>", html, flags=re.S)
    hooked = [f for f in forms if "data-tr-kind" in f]
    assert hooked, "no form carries the suggestion hooks"
    for f in hooked:
        assert f'data-label="{NOTE[lang]}"' in f, (lang, f[:120])
        assert "csrf_token" in f
        langs = re.findall(r'data-tr-lang="(\w+)"', f)
        assert set(langs) <= {"ar", "en", "zh"}
    kinds = set(re.findall(r'data-tr-kind="(\w+)"', html))
    assert {"department", "branch", "title", "person_name"} <= kinds
    assert "/static/translate-suggest.js" in html


def test_en_zh_fields_are_not_browser_required_because_the_server_translates_on_save(pgapp):
    _login(pgapp)
    html = _page(pgapp, "/employees", "ar").text
    for name in ("name_en", "name_zh", "position_en", "position_zh", "full_name_latin"):
        for tag in re.findall(rf'<input name="{name}"[^>]*>', html):
            assert not re.search(r"\brequired\b", tag), tag


def test_leave_types_form_has_hooks(pgapp):
    _login(pgapp)
    html = _page(pgapp, "/leave", "ar").text
    assert html.count('data-tr-kind="leave_type"') == 3 and f'data-label="{NOTE["ar"]}"' in html


def test_script_only_fills_empty_or_untouched_suggestions_and_never_saves():
    js = open("app/static/translate-suggest.js", encoding="utf-8").read()
    assert "'/translate-suggest'" in js and "textContent" in js and "innerHTML" not in js
    assert "f.value.trim() === '' || f.dataset.trAuto === '1'" in js
    assert ".submit(" not in js

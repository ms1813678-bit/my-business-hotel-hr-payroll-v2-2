"""The add/edit forms take one language per name; only the optional Latin name keeps a silent preview.

Real PostgreSQL routes, synthetic data. Nothing on a form is required in two languages.
"""
import re

import pytest

from tests.test_g4_payroll_real_pg_flow import _login, pgapp  # noqa: F401

NOTE = {"ar": "ترجمة تلقائية", "en": "Automatic translation", "zh": "自动翻译"}


def _page(pgapp, path, lang):
    pgapp.cookies.set("my_hr_language", lang)
    return pgapp.get(path)


@pytest.mark.parametrize("lang", ["ar", "en", "zh"])
def test_employee_page_previews_only_the_latin_name(pgapp, lang):
    _login(pgapp)
    html = _page(pgapp, "/employees", lang).text
    assert set(re.findall(r'data-tr-kind="(\w+)"', html)) == {"person_name"}
    assert "/static/translate-suggest.js" in html
    for form in re.findall(r"<form[^>]*>.*?</form>", html, flags=re.S):
        if "data-tr-kind" in form:
            assert f'data-label="{NOTE[lang]}"' in form
            assert "csrf_token" in form
    assert f'data-label="{NOTE[lang]}"' in html


def test_english_and_chinese_name_fields_are_never_required(pgapp):
    _login(pgapp)
    html = _page(pgapp, "/employees", "ar").text
    for name in ("name_en", "name_zh", "position_en", "position_zh", "full_name_latin"):
        for tag in re.findall(rf'<input name="{name}"[^>]*>', html):
            assert not re.search(r"\brequired\b", tag), tag


def test_department_and_title_are_typed_in_english_only(pgapp):
    _login(pgapp)
    html = _page(pgapp, "/employees", "ar").text
    assert 'name="position_zh"' not in html and 'name="position_en"' not in html
    dept_form = re.search(r'<form method="post" action="/departments".*?</form>', html, flags=re.S).group(0)
    assert 'name="name_en"' not in dept_form and 'name="name_zh"' not in dept_form


def test_leave_type_form_asks_for_the_arabic_name_only(pgapp):
    _login(pgapp)
    html = _page(pgapp, "/leave", "ar").text
    assert 'data-tr-kind="leave_type"' not in html
    form = re.search(r'<form method="post" action="/leave/types".*?</form>', html, flags=re.S).group(0)
    assert 'name="name_ar"' in form and "required" in form
    assert not re.search(r'<input name="name_en"[^>]*required', form)
    assert not re.search(r'<input name="name_zh"[^>]*required', form)


def test_script_only_fills_empty_or_untouched_suggestions_and_never_saves():
    js = open("app/static/translate-suggest.js", encoding="utf-8").read()
    assert "'/translate-suggest'" in js and "textContent" in js and "innerHTML" not in js
    assert "f.value.trim() === '' || f.dataset.trAuto === '1'" in js
    assert ".submit(" not in js

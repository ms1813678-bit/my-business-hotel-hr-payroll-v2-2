"""One language picker in the app, not two (11 Dec 2026).

The reviewer found two shapes for the same control: `_header_language_picker.html`, which names each language in the
page's language, and `_language_picker.html`, which names them natively. The second one was included by no template -
it was dead code that still looked like a live alternative.

The decision of 11 Dec 2026: one file, and the names stay in the page's language, because Mo's rule «كل صفحة بلغتها من غير خلط»
is written and its only stated exceptions are the hotel name and the logo. A native-name picker would put the Arabic
word «العربية» on an English page, and the language-purity guard forbids exactly that.
"""
import pathlib
import re

from fastapi.testclient import TestClient

from app.main import app

TEMPLATES = pathlib.Path("app/templates")


def test_the_app_has_one_language_picker_file():
    pickers = sorted(p.name for p in TEMPLATES.glob("*language_picker*.html"))
    assert pickers == ["_header_language_picker.html"], (
        f"a second picker exists again: {pickers}")


def test_every_template_that_shows_a_picker_includes_the_same_one():
    includes = {}
    for path in TEMPLATES.glob("*.html"):
        for name in re.findall(r'include "(_[a-z_]*language_picker\.html)"', path.read_text(encoding="utf-8")):
            includes.setdefault(name, []).append(path.name)
    expected = {"_header_language_picker.html": {"base.html", "login.html", "recover.html", "settings.html"}}
    as_sets = {name: set(pages) for name, pages in includes.items()}
    assert as_sets == expected, (
        f"a page includes a picker nobody else uses: {includes}")


def test_the_picker_names_each_language_in_the_pages_language():
    """The surviving picker translates its three names with the page, so no page carries a second script."""
    source = (TEMPLATES / "_header_language_picker.html").read_text(encoding="utf-8")
    assert "page_names" in source
    assert "data-no-translate" not in source, "the names are translated with the page, not pinned to their own script"
    with TestClient(app) as client:
        client.cookies.set("my_hr_language", "en")
        page = client.get("/login")
        picker = re.search(r'<details class="language-picker">.*?</details>', page.text, re.DOTALL)
        assert picker, "the picker is not on the login page"
        text = picker.group(0)
        # aria-label is translated too, so it is part of what the page shows: a screen reader says it out loud.
        assert not re.search(r"[\u0600-\u06ff]", text), (
            "an English page carries Arabic inside its language picker: " + text[:200])
        for name in ("English", "Arabic", "Chinese"):
            assert name in text, (name, text[:200])


def _error_page(language):
    """The page `_friendly_error_page` builds: it is returned as it is built, so nothing translates it afterwards."""
    import re
    from types import SimpleNamespace

    from app.main import _friendly_error_page

    request = SimpleNamespace(state=SimpleNamespace(language=language),
                              url=SimpleNamespace(query=""), headers={})
    page = _friendly_error_page(request, 409, "تعذّر طباعة كشف الرواتب", "سبب الرفض", details="موظف")
    picker = re.search(r'<div class="lang">.*?</div>', page.body.decode(), re.DOTALL)
    assert picker, "the error page has no language picker"
    return picker.group(0)


def test_the_error_page_picker_reads_in_the_pages_language():
    """Every English and Chinese error page carried an Arabic picker until 11 Dec 2026."""
    for language in ("en", "zh"):
        text = _error_page(language)
        assert not re.search(r"[\u0600-\u06ff]", text), (
            f"the {language} error page carries Arabic in its picker: " + text[:200])
    assert "English" in _error_page("en") and "Chinese" in _error_page("en")
    assert "英语" in _error_page("zh") and "中文" in _error_page("zh")
    # The Arabic page still reads its own names, and no translated one.
    arabic_page = _error_page("ar")
    for name in ("العربية", "الإنجليزية", "الصينية"):
        assert name in arabic_page, (name, arabic_page[:200])

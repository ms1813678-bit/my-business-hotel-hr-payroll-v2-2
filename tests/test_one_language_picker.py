"""One language picker in the app, not two (11 Dec 2026).

The reviewer found two shapes for the same control: `_header_language_picker.html`, which names each language in the
page's language, and `_language_picker.html`, which names them natively. The second one was included by no template -
it was dead code that still looked like a live alternative.

Main's decision: one file, and the names stay in the page's language, because Mo's rule «كل صفحة بلغتها من غير خلط»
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
        assert not re.search(r"[\u0600-\u06ff]", re.sub(r'aria-label="[^"]*"', "", text)), (
            "an English page carries Arabic inside its language picker: " + text[:200])
        for name in ("English", "Arabic", "Chinese"):
            assert name in text, (name, text[:200])

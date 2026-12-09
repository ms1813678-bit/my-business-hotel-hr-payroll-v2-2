"""The runtime i18n gate (Main, 9 Dec 2026): no English or Chinese page may render one Arabic character.

The static audit reads templates and the translation layer rewrites HTML text nodes. Neither sees a string built inside
`<script>`, and that is exactly how `/staff-actions` kept the Arabic word for "delete" on the English and Chinese pages.
This gate renders the pages the app can serve without a parameter and reads the bytes the browser gets.

What it does not prove: pages that need an id (employee, payroll run, import batch). Those need a seeded database and
are not in this gate.
"""
import pytest

from scripts.i18n_runtime_gate import build_app, check, crawl

INJECTED = "زززز"


@pytest.fixture(scope="module")
def app():
    return build_app()


def _inject_into_every_page(monkeypatch, word):
    """Append `word` to the HTML of every rendered page, before the translation layer runs - so the gate sees exactly
    what a template that still holds Arabic would produce."""
    import app.main as main

    original = main.templates.TemplateResponse

    def _with_extra_word(*args, **kwargs):
        response = original(*args, **kwargs)
        response.body = response.body + f"<p>{word}</p>".encode("utf-8")
        return response

    monkeypatch.setattr(main.templates, "TemplateResponse", _with_extra_word)


def test_the_real_tree_renders_no_arabic_on_english_or_chinese_pages(app):
    results = [(language, *crawl(app, language)) for language in ("en", "zh")]
    assert check(results) == [], check(results)


def test_the_gate_fails_on_one_injected_arabic_word(app, monkeypatch):
    _inject_into_every_page(monkeypatch, INJECTED)
    leaks, _unmeasured = crawl(app, "en", ["/reports"])
    assert leaks and leaks[0][0] == "/reports", leaks


def test_the_gate_passes_when_the_same_word_is_translated(app, monkeypatch):
    # `حذف` is in the catalog, so the translation layer rewrites it and the page stays pure: the gate fails on Arabic
    # that reaches the browser, not on Arabic in the source.
    _inject_into_every_page(monkeypatch, "حذف")
    leaks, _unmeasured = crawl(app, "en", ["/reports"])
    assert leaks == [], leaks

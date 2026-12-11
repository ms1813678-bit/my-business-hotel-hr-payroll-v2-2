"""A page renders the same whichever module is imported first.

The suite carried an order dependency for weeks: a guard test in tests/test_display_localization.py installed a strict
finalize on the shared Jinja environment, and a template compiled under it stayed in the cache, so every later test
that rendered a page in the same process failed with `TypeError: 'NoneType' object is not callable` inside the language
picker. Two files run in order showed it (9 failures); the twenty files a change to leave.html or advances.html pulls
in showed 62. Running the suite in one order and hoping proves nothing about the next order, so each case here is a
separate process with the imports the other way round, and both must render the page.

Mutation: put `main_module.templates.env.finalize = strict_finalize` back without clearing the cache in
tests/test_display_localization.py, and the two-file run in that order goes red again.
"""
import subprocess
import sys
import textwrap

import pytest

PROBE = textwrap.dedent(
    """
    {first}
    from fastapi.testclient import TestClient
    from app import main

    with TestClient(main.app) as client:
        page = client.get("/login")
    assert page.status_code == 200, page.status_code
    assert "language-picker" in page.text, "the header picker is missing from the page"
    assert "الإنجليزية" in page.text, "the picker did not name the languages"
    print("rendered")
    """
)


@pytest.mark.parametrize("first", ["import app.main", "import app.i18n"])
def test_a_page_renders_whichever_module_is_imported_first(first):
    result = subprocess.run(
        [sys.executable, "-c", PROBE.format(first=first)],
        capture_output=True, text=True, timeout=120, check=False,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    assert "rendered" in result.stdout

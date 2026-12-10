"""The developer credit in the footer.

Mo, 21 Nov 2026 05:00-05:33 and 1 Dec 2026 19:41: the two names are his sons and alternate between pages ("keep as each
page has it"); only the year moved to 2027. The old code alternated on every render through a counter, so one page
changed its name when the owner refreshed it, and login.html carried a hardcoded name of its own (Main, 10 Dec 2026).
The page's own path decides now.
"""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import _CREDIT_NAMES, _credit_name_for_path, app


def _shown(page: str) -> str:
    return page.split("Developed by ")[1].split(" · ")[0]


def test_the_credit_carries_2027_and_never_2026():
    client = TestClient(app)
    for _ in range(3):
        page = client.get("/login").text
        assert "Developed by " in page and "· 2027" in page
        assert "· 2026" not in page


def test_the_same_page_shows_the_same_name_on_every_render():
    """The defect Main saw: one page, two names, a refresh apart."""
    client = TestClient(app)
    names = {_shown(client.get("/login").text) for _ in range(4)}
    assert len(names) == 1, names
    assert names <= set(_CREDIT_NAMES)


def test_the_name_is_decided_by_the_page_path_only():
    assert _credit_name_for_path("/login") == _credit_name_for_path("/login")
    assert {_credit_name_for_path(path) for path in ("/login", "/sync/status", "/schedules")} <= set(_CREDIT_NAMES)


def test_both_names_reach_real_pages():
    """Alternating between pages means neither name takes over the app."""
    paths = set()
    for route in app.routes:
        inner = getattr(route, "original_router", None)
        for one in (inner.routes if inner is not None else [route]):
            path = getattr(one, "path", "")
            if path.startswith("/") and "{" not in path:
                paths.add(path)
    assert {_credit_name_for_path(path) for path in paths} == set(_CREDIT_NAMES)


def test_no_template_carries_a_credit_name_of_its_own():
    """The login page's hardcoded name is what made two pages disagree; no template may name a credit again."""
    for template in Path("app/templates").rglob("*.html"):
        text = template.read_text(encoding="utf-8")
        for name in _CREDIT_NAMES:
            assert name not in text, f"{template} names {name} itself instead of using credit_name()"

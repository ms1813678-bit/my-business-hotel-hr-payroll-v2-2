"""The developer credit in the footer.

Mo, 1 Dec 2026 19:41 (relayed): only the year of the footer credit changes to 2027; both names stay.

Main, 10 Dec 2026: the same session showed "Abu Dalida" on one page and "Abu Younes" on the next, because the two names
alternated on every render (62b) and the login page carried a hardcoded copy of its own. The credit is now one line from
one constant, on every page, in the wording the project notebook records (E1): both names together.
"""
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import CREDIT_TEXT, _CREDIT_NAMES, app

EXPECTED = "Developed by Abu Younes/Abu Dalida · 2027"


def test_rendered_footer_carries_both_names_with_2027_and_never_2026():
    """Asserted on the rendered page, three renders in a row: the credit cannot change between them."""
    client = TestClient(app)
    for _ in range(3):
        page = client.get("/login").text
        assert EXPECTED in page, page[-400:]
        assert "· 2026" not in page


def test_the_credit_comes_from_one_constant():
    assert CREDIT_TEXT == "/".join(_CREDIT_NAMES) == "Abu Younes/Abu Dalida"


def test_no_template_carries_a_credit_name_of_its_own():
    """The login page's hardcoded name is what made two pages disagree; no template may name a credit again."""
    for path in Path("app/templates").rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        for name in _CREDIT_NAMES:
            assert name not in text, f"{path} names {name} itself instead of using credit_name()"

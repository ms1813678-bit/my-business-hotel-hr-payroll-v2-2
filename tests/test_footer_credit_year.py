"""Mo, 1 Dec 2026 19:41 (relayed): only the year of the footer credit changes to 2027; both names stay on their paths."""
import re

from fastapi.testclient import TestClient

from app.main import _CREDIT_NAMES, app

CREDIT = re.compile(r"Developed by ([A-Za-z ]+) · 2027")


def test_rendered_footer_carries_a_credit_name_with_2027_and_never_2026():
    """Asserted on the rendered page: the credit alternates per render (62b), so the year is what is checked here."""
    client = TestClient(app)
    for _ in range(3):
        page = client.get("/login").text
        assert "· 2026" not in page
        match = CREDIT.search(page)
        assert match and match.group(1).strip() in _CREDIT_NAMES, page[-400:]


def test_both_credit_names_stay_in_the_footer():
    assert set(_CREDIT_NAMES) == {"Abu Younes", "Abu Dalida"}

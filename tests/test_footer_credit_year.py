"""Mo, 1 Dec 2026 19:41 (relayed): only the year of the footer credit changes to 2027; both names stay on their paths."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app

TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "templates"


def test_base_template_credit_lines_end_in_2027_and_keep_both_names():
    text = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    assert "Developed by Abu Younes · 2027" in text and "Developed by Abu Dalida · 2027" in text
    assert not re.search(r"Developed by [A-Za-z ]+ · 2026", text)


def test_login_page_credit_year_is_2027():
    page = TestClient(app).get("/login").text
    assert "Developed by Abu Younes · 2027" in page and "· 2026" not in page

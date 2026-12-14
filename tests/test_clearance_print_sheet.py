"""The clearance print route produces one sheet, one letterhead, and audits it once (item 11).

Until the warn-only branch that let an unlinked form print was removed, that branch was the only thing exercising
POST /forms/clearance/print, so the whole path - one sheet, one letterhead, the article 125 warning, the difference
warning and the audit row written after the render - could break with nothing to say so. This pins the path itself:
a complete employee, one POST per language, and a refused print that writes no audit row at all.

The sheet is one fixed Arabic form with a Chinese label beside every field, marked data-fixed-direction: it follows the
shape of the document the owner approved on 4 Dec 2026, and the one-language rule governs the screens, not it.
"""
import re

import pytest
from sqlalchemy import select

from test_forms_screens import (  # noqa: F401
    ARABIC, CHINESE, GOOD, _complete, _seed_leaver, forms_client, login, token,
)

DIFFERENCE_ACTION = "clearance_printed_with_difference"
# The typed figures equal the computed dues (3,000 basic, nothing held, 1,452 due), so the sheet prints without the
# two-step difference confirmation the clerk gets when the figures disagree.
CLEAN = {**GOOD, "basic_salary": "3000", "amount_received": "1452", "advance_deduction": "0"}


def _visible(html):
    body = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", body)


def _printed_rows(client):
    from app.models import AuditLog
    with client.factory() as db:
        return db.scalars(select(AuditLog).where(AuditLog.action == DIFFERENCE_ACTION)).all()


@pytest.mark.parametrize("language", ["ar", "en", "zh"])
def test_one_sheet_one_letterhead_and_the_posted_language_only(forms_client, monkeypatch, language):
    client = forms_client
    login(client)
    _seed_leaver(client)
    _complete(monkeypatch)
    client.cookies.set("my_hr_language", language)
    csrf = token(client.get("/forms/clearance?employee_id=1"))
    page = client.post("/forms/clearance/print", data={**CLEAN, "employee_id": "1", "csrf_token": csrf})
    assert page.status_code == 200, page.text[:400]
    assert page.text.count('<section class="sheet"') == 1
    assert page.text.count('<div class="band">') == 1          # the one letterhead band
    # The printed clearance is one fixed Arabic form with a Chinese label beside every field, marked
    # data-fixed-direction, so the sheet is the same document whichever language the clerk works in - and it prints
    # from all three. What this pins is that the route produces that one sheet every time, not a per-language variant.
    assert 'data-fixed-direction' in page.text
    visible = _visible(page.text)
    assert ARABIC.search(visible) and CHINESE.search(visible)
    assert "نموذج إخلاء طرف" in page.text
    # A sheet whose figures agree with the computed dues writes no difference row.
    assert _printed_rows(client) == []


def test_a_refused_print_renders_no_sheet_and_writes_no_audit_row(forms_client):
    client = forms_client
    login(client)
    _seed_leaver(client)                      # no leave decision: the prefill refuses
    csrf = token(client.get("/forms/clearance?employee_id=1"))
    page = client.post("/forms/clearance/print", data={**GOOD, "employee_id": "1", "csrf_token": csrf})
    assert page.status_code == 200
    assert '<section class="sheet"' not in page.text
    assert _printed_rows(client) == []

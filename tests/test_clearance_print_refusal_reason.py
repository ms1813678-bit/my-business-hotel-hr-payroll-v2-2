"""A refused clearance print says why, and leaves a log line.

The print route answered every refusal with one sentence about the dues and the debt, so a clerk whose actual problem
was a leave decision that was never saved went looking at the amounts (Main, 10 Dec 2026). The sentence the prefill
already knows is now the one shown, and each refusal is logged with the employee, the reason and the route: a refusal
that only reaches the page reads in the server log as a plain 200.

The status code stays 200: the refusal is a page, not a transport error.
Synthetic data only.
"""
import logging

from test_forms_screens import GOOD, _seed_leaver, forms_client, login, post  # noqa: F401,F811

GENERIC = "تعذر التأكد من المستحقات والدين"
LEAVE_NOT_SAVED = "قرار الإجازة غير موجود أو غير مكتمل"
CLEARANCE = {**GOOD, "employee_id": "1"}


def _refused_print(client):
    """A print of a connected clearance whose leave decision was never saved: the prefill names that cause."""
    _seed_leaver(client)
    login(client)
    return post(client, "/forms/clearance/print", CLEARANCE)


def test_refusal_names_the_prefill_reason_not_the_dues(forms_client):
    response = _refused_print(forms_client)
    assert response.status_code == 200
    assert LEAVE_NOT_SAVED in response.text
    assert GENERIC not in response.text


def test_refusal_is_logged_with_employee_reason_and_route(forms_client, caplog):
    with caplog.at_level(logging.WARNING, logger="app.forms_routes"):
        _refused_print(forms_client)
    lines = [r.getMessage() for r in caplog.records if "form refused" in r.getMessage()]
    assert lines, "a refused clearance print left no log line"
    assert any("/forms/clearance/print" in line and "employee=1" in line and "leave_line_incomplete" in line
               for line in lines), lines

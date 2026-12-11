"""A lock timeout says "the system is busy, nothing was saved", never "unexpected error, call the operator".

Measured through the real app handler: the route raises the driver's own shape (a psycopg error carrying sqlstate
55P03 and the text "canceling statement due to lock timeout"), and the assertions read the answer the employee gets.

Mutation that must turn this red: delete the lock branch in app.main.database_unavailable_handler. The global handler
then answers 500 with "تعذر إكمال العملية.", and every assertion in the first test fails - which is the point, because
the operator line is what the employee used to see for a three-second wait.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import main
from app.database_busy import MESSAGE
from app.refusal_messages import GENERIC_SENTENCE

PROBE = "/__lock_timeout_probe"
EN = "The system is busy with another operation. Nothing was saved. Try again in a moment."


class _LockNotAvailable(Exception):
    """The driver's shape: a psycopg error carrying sqlstate 55P03."""
    sqlstate = "55P03"

    def __str__(self):
        return "canceling statement due to lock timeout"


class _RefusedConnection(Exception):
    def __str__(self):
        return "connection refused"


class _PlainFault(Exception):
    sqlstate = "08006"

    def __str__(self):
        return "something else broke"


@pytest.fixture()
def client():
    @main.app.get(PROBE)
    def _probe(kind: str = "lock"):  # pragma: no cover - driven through the client
        orig = {"lock": _LockNotAvailable, "down": _RefusedConnection, "other": _PlainFault}[kind]()
        raise OperationalError("SELECT 1", {}, orig)

    with TestClient(main.app, raise_server_exceptions=False) as test_client:
        yield test_client
    main.app.router.routes[:] = [route for route in main.app.router.routes if getattr(route, "path", "") != PROBE]


def test_lock_timeout_answers_busy_and_never_the_operator_line(client):
    response = client.get(PROBE, headers={"accept": "text/html,application/xhtml+xml"})
    assert response.status_code == 503, "a busy database is 'try again later', not a server error"
    assert MESSAGE in response.text, "the employee is told the system is busy and that nothing was saved"
    assert "مسؤول التشغيل" not in response.text, "a three-second wait must not send the employee to the technician"
    assert "تعذر إكمال العملية" not in response.text, "the global handler caught it, so the lock branch is not working"
    assert GENERIC_SENTENCE not in response.text


def test_lock_timeout_json_carries_retry_after(client):
    response = client.get(PROBE, headers={"accept": "application/json"})
    assert response.status_code == 503
    assert response.json()["detail"] == MESSAGE
    assert response.headers["retry-after"] == "3"


def test_lock_timeout_is_translated_on_both_other_languages(client):
    english = client.get(PROBE, headers={"accept": "application/json"}, cookies={"my_hr_language": "en"})
    assert english.json()["detail"] == EN
    chinese = client.get(PROBE, headers={"accept": "application/json"}, cookies={"my_hr_language": "zh"})
    assert chinese.json()["detail"] == "系统正忙于其他操作，未保存任何更改。请稍后重试。"


def test_a_refused_connection_still_gets_the_database_down_page(client):
    """The new branch must not swallow the fault it sits next to."""
    response = client.get(PROBE, params={"kind": "down"}, headers={"accept": "text/html,application/xhtml+xml"})
    assert response.status_code == 503
    assert "خدمة قاعدة البيانات متوقفة" in response.text
    assert MESSAGE not in response.text


def test_another_operational_fault_keeps_the_generic_answer(client):
    """And it must not widen: an unrelated operational error is still the unexpected-error page."""
    response = client.get(PROBE, params={"kind": "other"}, headers={"accept": "text/html,application/xhtml+xml"})
    assert response.status_code == 500
    assert "تعذر إكمال العملية" in response.text
    assert MESSAGE not in response.text

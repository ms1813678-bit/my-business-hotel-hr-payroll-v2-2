from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.main import app


def test_health_answers_ok_without_touching_the_database(monkeypatch):
    """Liveness only (security review L3, 4 Dec 2026): an answer must never be read as "the database works".

    The connection is broken on purpose, which is the test's own setup and not a failure. This used to carry a marker
    so an autouse fixture could skip its cleanup; that fixture is gone (10 Dec 2026, Instinct: its premise was dead), so
    there is nothing left to skip and nothing to mark.
    """
    def fail_connect():
        raise OperationalError("SELECT 1", {}, Exception("database unavailable"))

    monkeypatch.setattr("app.main.engine.connect", fail_connect)
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

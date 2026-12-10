import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.main import app


@pytest.mark.database_unavailable_by_design
def test_health_answers_ok_without_touching_the_database(monkeypatch):
    """Liveness only (security review L3, 4 Dec 2026): an answer must never be read as "the database works".

    The connection is broken on purpose, so the session fixture that clears the restore flag cannot run afterwards:
    the marker says that is the setup, not a failure.
    """
    def fail_connect():
        raise OperationalError("SELECT 1", {}, Exception("database unavailable"))

    monkeypatch.setattr("app.main.engine.connect", fail_connect)
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

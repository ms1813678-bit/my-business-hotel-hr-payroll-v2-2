from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.main import app


def test_health_answers_ok_without_touching_the_database(monkeypatch):
    """Liveness only (security review L3, 4 Dec 2026): an answer must never be read as "the database works"."""
    def fail_connect():
        raise OperationalError("SELECT 1", {}, Exception("database unavailable"))

    monkeypatch.setattr("app.main.engine.connect", fail_connect)
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

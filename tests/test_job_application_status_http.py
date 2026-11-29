"""Job application status route: a status outside the allowed list is refused with 400 and changes nothing."""
import pytest

from app.job_application import STATUSES, dummy_data, to_storage
from app.models import AuditLog, JobApplication
from tests.test_dashboard_alerts import client, csrf, login  # noqa: F401


@pytest.fixture()
def app_id(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.job_application_routes.SessionLocal", client.test_session_factory)
    data = dummy_data()
    with client.test_session_factory() as db:
        row = JobApplication(first_name=data.first_name, father_name=data.father_name, mobile=data.mobile,
                             data=to_storage(data), created_by="test")
        db.add(row)
        db.commit()
        return row.id


def _post_status(client, app_id, status):
    login(client)
    token = csrf(client.get("/applications"))
    return client.post(f"/applications/{app_id}/status", data={"status": status, "csrf_token": token},
                       follow_redirects=False)


def _state(client, app_id):
    with client.test_session_factory() as db:
        status = db.get(JobApplication, app_id).status
        audits = db.query(AuditLog).filter(AuditLog.action == "job_application_status").count()
    return status, audits


@pytest.mark.parametrize("bad", ["bogus", "", "NEW", "new ", "accepted;", "جديد"])
def test_invalid_status_is_400_and_changes_nothing(client, app_id, bad):  # noqa: F811
    response = _post_status(client, app_id, bad)
    assert response.status_code == 400
    assert _state(client, app_id) == ("new", 0)


def test_missing_status_field_is_400(client, app_id):  # noqa: F811
    login(client)
    token = csrf(client.get("/applications"))
    response = client.post(f"/applications/{app_id}/status", data={"csrf_token": token}, follow_redirects=False)
    assert response.status_code == 400
    assert _state(client, app_id) == ("new", 0)


@pytest.mark.parametrize("good", STATUSES)
def test_every_allowed_status_is_saved_and_audited(client, app_id, good):  # noqa: F811
    response = _post_status(client, app_id, good)
    assert response.status_code == 303
    assert _state(client, app_id) == (good, 1)

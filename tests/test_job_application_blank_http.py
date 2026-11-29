"""Blank job application form download: an empty Word form for hand filling (Mo, 2026-11-29 00:20).

System-admin only, audited without any applicant data, and never parsed as an application id.
"""
import io
import re
import zipfile

import pytest

from app.job_application_routes import DOCX_TYPE
from app.models import AuditLog
from tests.test_dashboard_alerts import client, login  # noqa: F401


@pytest.fixture()
def patched(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.job_application_routes.SessionLocal", client.test_session_factory)
    return client


def test_blank_form_downloads_an_empty_valid_docx(patched):
    login(patched)
    response = patched.get("/applications/blank.docx")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(DOCX_TYPE)
    z = zipfile.ZipFile(io.BytesIO(response.content))
    assert z.testzip() is None and "word/document.xml" in z.namelist()
    text = re.sub(r"<[^>]+>", "|", z.read("word/document.xml").decode())
    assert "{{" not in text and "}}" not in text
    assert "نموذج السيرة الذاتية / Personal History Form" in text


def test_blank_form_is_not_parsed_as_an_application_id(patched):
    login(patched)
    # /applications/{application_id} takes an int; if route order regresses this becomes a 422.
    assert patched.get("/applications/blank.docx").status_code == 200


def test_blank_form_download_is_audited_without_applicant_data(patched):
    login(patched)
    patched.get("/applications/blank.docx")
    with patched.test_session_factory() as db:
        rows = db.query(AuditLog).filter(AuditLog.action == "job_application_blank_exported").all()
    assert len(rows) == 1
    assert rows[0].entity_type == "job_application" and rows[0].entity_id == "-"
    assert rows[0].new_value is None


def test_blank_form_requires_a_logged_in_admin(client):  # noqa: F811
    response = client.get("/applications/blank.docx", follow_redirects=False)
    assert response.status_code in (303, 401, 403)

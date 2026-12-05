"""POST /schedules/security-export: same access as the weekly export, CSRF, the file name, a refusal. Builder stubbed here;
the workbook itself is covered by test_security_month_workbook.py."""
import uuid
from datetime import date

from app import security_month_workbook
from tests.test_schedule_routes import XLSX, add_account, csrf, login, schedule_client  # noqa: F401


def test_the_assistant_downloads_the_month_and_the_name_carries_the_month(schedule_client, monkeypatch):  # noqa: F811
    client = schedule_client
    seen = []
    monkeypatch.setattr(security_month_workbook, "build_empty_month_workbook",
                        lambda db, month_start, **kw: seen.append(month_start) or b"PK-synthetic-month")
    username = add_account(client, "sch-sec-%s" % uuid.uuid4().hex[:6], "assistant_manager")
    login(client, username)
    token = csrf(client.get("/schedules"))
    response = client.post("/schedules/security-export", data={"month": "2026-12", "csrf_token": token}, follow_redirects=False)
    assert response.status_code == 200 and response.headers["content-type"] == XLSX
    assert 'filename="schedule-Security-2026-12.xlsx"' in response.headers["content-disposition"]
    assert response.content == b"PK-synthetic-month" and seen == [date(2026, 12, 1)]


def test_the_month_export_needs_csrf_and_a_login(schedule_client):  # noqa: F811
    client = schedule_client
    assert client.post("/schedules/security-export", data={"month": "2026-12"}, follow_redirects=False).status_code in (303, 401, 403)
    login(client)
    assert client.post("/schedules/security-export", data={"month": "2026-12"}, follow_redirects=False).status_code == 403


def test_a_refusal_goes_back_to_the_screen_and_the_screen_offers_the_button(schedule_client, monkeypatch):  # noqa: F811
    client = schedule_client
    login(client)

    def refuse(db, month_start, **kw):
        raise ValueError("Security needs at least two active employees.")

    monkeypatch.setattr(security_month_workbook, "build_empty_month_workbook", refuse)
    page = client.get("/schedules?month=2026-12")
    assert 'action="/schedules/security-export"' in page.text
    response = client.post("/schedules/security-export", data={"month": "2026-12", "csrf_token": csrf(page)}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"].startswith("/schedules?error=export")


def test_a_bad_month_is_refused_not_replaced_by_the_current_month(schedule_client, monkeypatch):  # noqa: F811
    client = schedule_client
    login(client)
    called = []
    monkeypatch.setattr(security_month_workbook, "build_empty_month_workbook",
                        lambda db, month_start, **kw: called.append(month_start) or b"PK")
    token = csrf(client.get("/schedules"))
    for bad in ("2026-13", "", "../x", "2026-00", "2026-1", "20261-01"):
        response = client.post("/schedules/security-export", data={"month": bad, "csrf_token": token}, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"].startswith("/schedules?error=export"), bad
    assert called == []


def test_the_month_download_writes_one_audit_row(schedule_client, monkeypatch):  # noqa: F811
    from sqlalchemy import select
    from app.models import AuditLog
    client = schedule_client
    monkeypatch.setattr(security_month_workbook, "build_empty_month_workbook", lambda db, month_start, **kw: b"PK")
    login(client)
    token = csrf(client.get("/schedules"))
    assert client.post("/schedules/security-export", data={"month": "2031-02", "csrf_token": token},
                       follow_redirects=False).status_code == 200
    from app.db import SessionLocal
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "schedule_security_month_exported",
                                                 AuditLog.entity_id == "2031-02")).all()
        assert len(rows) == 1 and rows[0].entity_type == "schedule_security_month" and rows[0].actor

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
    from sqlalchemy import func, select
    from app.db import SessionLocal
    from app.models import AuditLog
    client = schedule_client
    monkeypatch.setattr(security_month_workbook, "build_empty_month_workbook", lambda db, month_start, **kw: b"PK")
    login(client)
    token = csrf(client.get("/schedules"))

    def count(db):
        return db.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "schedule_security_month_exported", AuditLog.entity_id == "2031-02"))

    with SessionLocal() as db:
        before = count(db)
    assert client.post("/schedules/security-export", data={"month": "2031-02", "csrf_token": token},
                       follow_redirects=False).status_code == 200
    with SessionLocal() as db:
        assert count(db) == before + 1
        row = db.scalars(select(AuditLog).where(AuditLog.action == "schedule_security_month_exported")
                         .order_by(AuditLog.id.desc())).first()
        assert row.entity_type == "schedule_security_month" and row.actor and row.new_value == "empty_month_sheet_exported"


def test_audit_labels_for_the_month_export_in_three_languages():
    from app.audit_display import ACTION_LABELS, ENTITY_LABELS, detail_label
    from app.i18n import translate_text
    assert ACTION_LABELS["schedule_security_month_exported"] == "تصدير جدول الأمن الشهري"
    assert ENTITY_LABELS["schedule_security_month"] == "جدول أمن شهري"
    assert translate_text(ACTION_LABELS["schedule_security_month_exported"], "en") == "Security month sheet exported"
    assert translate_text(ENTITY_LABELS["schedule_security_month"], "en") == "Security month sheet"
    assert translate_text(ACTION_LABELS["schedule_security_month_exported"], "zh") == "导出安保月度排班表"
    assert translate_text(ENTITY_LABELS["schedule_security_month"], "zh") == "安保月度排班表"
    assert detail_label("empty_month_sheet_exported", "ar") == "تصدير جدول الأمن الشهري"
    assert detail_label("empty_month_sheet_exported", "en") == "Security month sheet exported"
    assert detail_label("empty_month_sheet_exported", "zh") == "导出安保月度排班表"


def test_the_export_follows_the_ui_language(schedule_client, monkeypatch):  # noqa: F811
    client = schedule_client
    seen = []
    monkeypatch.setattr(security_month_workbook, "build_empty_month_workbook",
                        lambda db, month_start, **kw: seen.append(kw.get("language")) or b"PK")
    login(client)
    token = csrf(client.get("/schedules"))
    for language in ("ar", "en", "zh"):
        client.cookies.set("my_hr_language", language)
        assert client.post("/schedules/security-export", data={"month": "2026-12", "csrf_token": token},
                           follow_redirects=False).status_code == 200
    assert seen == ["ar", "en", "zh"]

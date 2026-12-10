"""Mo, 5 Dec 2026 00:43 and 00:52 (through Main): before a restore the screen shows the newest closed month, approved run
and recorded payment the selected copy would take back, and the second confirmation is a checkbox, not a typed word."""
from datetime import date, datetime, timedelta, UTC

import pytest
from sqlalchemy import select

from app.models import BackupRun, LeaveMonthClose, PayrollRun
from app.restore_preview import restore_loss_preview
from tests.test_backup_routes import backup_client, csrf, login  # noqa: F401


def _copy(db, created_at):
    run = BackupRun(backup_type="manual", status="success", archive_path="/tmp/synthetic.enc",
                    sha256="0" * 64, size_bytes=1, initiated_by="synthetic", created_at=created_at)
    db.add(run)
    db.flush()
    return run


def test_the_preview_lists_the_closed_month_and_approved_run_the_copy_would_take_back(backup_client):  # noqa: F811
    with backup_client.test_session_factory() as db:
        copy = _copy(db, datetime(2026, 11, 1, 12, 0, tzinfo=UTC))
        db.add(LeaveMonthClose(year=2026, month=11, backup_run_id=copy.id, closed_by="synthetic",
                               closed_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
                               policy_snapshot_json="{}"))
        db.add(PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 1),
                          status="approved", created_by="synthetic", approved_by="synthetic",
                          approved_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC)))
        db.commit()
        preview = restore_loss_preview(db, copy_created_at=copy.created_at)
    assert preview["closed_month"] == "2026-11"
    assert preview["approved_run"] == {"month": "2026-11", "employees": 0}
    assert preview["reopened_run"] is None
    assert preview["payment"] is None
    assert preview["anything_lost"] is True


def test_a_copy_newer_than_everything_lists_nothing_as_lost(backup_client):  # noqa: F811
    with backup_client.test_session_factory() as db:
        _copy(db, datetime(2026, 11, 1, 12, 0, tzinfo=UTC))
        db.add(LeaveMonthClose(year=2026, month=10, backup_run_id=db.scalar(select(BackupRun.id)), closed_by="synthetic",
                               closed_at=datetime(2026, 10, 31, 9, 0, tzinfo=UTC), policy_snapshot_json="{}"))
        db.commit()
        newest = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
        preview = restore_loss_preview(db, copy_created_at=newest)
    assert preview == {"closed_month": None, "approved_run": None, "reopened_run": None, "payment": None,
                       "anything_lost": False}


def test_the_confirmation_screen_shows_what_will_be_lost_and_the_checkbox(backup_client):  # noqa: F811
    client = backup_client
    login(client)
    with client.test_session_factory() as db:
        copy = _copy(db, datetime(2026, 11, 1, 12, 0, tzinfo=UTC))
        db.commit()
        backup_id = copy.id
    page = client.get(f"/settings/backup/restore/preview?backup_id={backup_id}")
    assert page.status_code == 200
    assert "قبل الاستعادة: هذا ما سيُفقد" in page.text
    assert "أفهم أن هذه البيانات ستضيع وأطلب الاستعادة" in page.text
    assert 'name="lost_acknowledged"' in page.text


def test_the_restore_route_refuses_a_request_without_the_checkbox(backup_client):  # noqa: F811
    client = backup_client
    login(client)
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/restore",
        data={"csrf_token": token, "backup_id": "1", "reason": "Synthetic restore validation",
              "current_password": "Backup-Test-Password-123!"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=confirm" in response.headers["location"]


def test_a_run_reopened_after_the_copy_is_shown_as_lost(backup_client):  # noqa: F811
    """Review, 10 Dec 2026: a run approved before the copy and reopened after it has status "reopened" and an older
    approved_at, so the preview did not list it at all, and a restore would quietly bring the approval back."""
    with backup_client.test_session_factory() as db:
        copy = _copy(db, datetime(2026, 11, 1, 12, 0, tzinfo=UTC))
        db.add(PayrollRun(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), pay_date=date(2026, 11, 1),
                          status="reopened", created_by="synthetic", approved_by="synthetic",
                          approved_at=datetime(2026, 10, 31, 10, 0, tzinfo=UTC),
                          reopened_by="synthetic", reopened_at=datetime(2026, 11, 20, 9, 0, tzinfo=UTC),
                          reopen_reason="synthetic"))
        db.commit()
        preview = restore_loss_preview(db, copy_created_at=copy.created_at)
    assert preview["reopened_run"] == {"month": "2026-10"}
    assert preview["approved_run"] is None
    assert preview["anything_lost"] is True


def test_the_screen_names_a_reopened_run_as_reopened_not_as_approved(backup_client):  # noqa: F811
    """The preview has to say what is actually lost: a reopened run is not an approved run, and the screen used to have
    one sentence for both."""
    client = backup_client
    login(client)
    with client.test_session_factory() as db:
        copy = _copy(db, datetime(2026, 11, 1, 12, 0, tzinfo=UTC))
        db.add(PayrollRun(period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), pay_date=date(2026, 11, 1),
                          status="reopened", created_by="synthetic", approved_by="synthetic",
                          approved_at=datetime(2026, 10, 31, 10, 0, tzinfo=UTC),
                          reopened_by="synthetic", reopened_at=datetime(2026, 11, 20, 9, 0, tzinfo=UTC),
                          reopen_reason="synthetic"))
        db.commit()
        backup_id = copy.id
    page = client.get(f"/settings/backup/restore/preview?backup_id={backup_id}")
    assert page.status_code == 200
    assert "مسير أُعيد فتحه بعد النسخة" in page.text
    assert "2026-10" in page.text

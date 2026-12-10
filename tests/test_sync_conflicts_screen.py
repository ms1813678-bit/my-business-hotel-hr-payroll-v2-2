"""The manager's conflict list: every pending conflict is visible, and only the decisions a rule can apply are offered.

Main, 9 Dec 2026: a row a device could not apply is recorded as pending instead of wedging the device, and the manager
decides it on a screen. Accept exists only where a rule can apply it; a unique collision is reject-only.
"""
import re
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import app, templates
from app.models import SyncConflict
from app.security import hash_password
from app.sync_status_routes import register_sync_routes
from tests.test_sync_stage4_push import env  # noqa: F401
from tests.test_sync_step3_refused_list import _login, lst  # noqa: F401

PW = "Sync-Conflicts-Admin-Pass-123!"


@pytest.fixture()
def screen(lst):  # noqa: F811
    env = lst
    before = len(app.router.routes)
    assert register_sync_routes(app, templates, enabled=True, role="main")
    with env.factory() as db:
        db.add(SyncConflict(device_id=env.asst, origin_counter=707, entity="employees", uid=env.emp_uid, field="code",
                            reason="unique_collision", status="pending", device_new_value="DUP1",
                            main_value="DUP1", received_at=datetime.now(timezone.utc)))
        db.add(SyncConflict(device_id=env.asst, origin_counter=708, entity="employees", uid=env.emp_uid, field="full_name",
                            reason="same_field_changed", status="pending", device_new_value="From the device",
                            main_value="From main", received_at=datetime.now(timezone.utc)))
        db.commit()
    try:
        yield env
    finally:
        del app.router.routes[before:]


def _csrf(c):
    return re.search(r'name="csrf_token" value="([^"]+)"', c.get("/sync/conflicts").text).group(1)


def test_the_list_shows_every_pending_conflict_and_offers_only_the_decisions_that_apply(screen):
    with TestClient(app) as c:
        _login(c, screen.admin)
        text = c.get("/sync/conflicts").text
    # The row is there and the reason reaches the owner as a sentence, not as the stored code: the template renders
    # {{ c.reason|status_label }}, so looking for "unique_collision" in the page searched for something the screen is
    # right not to print (Main, 10 Dec 2026 - the screen was rendering three rows while the test read it as empty).
    assert screen.emp_uid in text
    assert "unique_collision" not in text and "same_field_changed" not in text
    assert "DUP1" in text and "From the device" in text and "From main" in text
    assert text.count("ارفض قيمة الجهاز") == 2          # reject is always offered
    assert text.count("اقبل قيمة الجهاز") == 1          # accept only for the changed field, never for a collision


def test_reject_records_the_decision_and_the_row_leaves_the_list(screen):
    with TestClient(app) as c:
        _login(c, screen.admin)
        token = _csrf(c)
        with screen.factory() as db:
            conflict_id = db.scalar(select(SyncConflict.id).where(SyncConflict.origin_counter == 707))
        done = c.post(f"/sync/conflicts/{conflict_id}/decide",
                      data={"csrf_token": token, "decision": "reject"}, follow_redirects=False)
        assert done.status_code == 303 and done.headers["location"] == "/sync/conflicts"
        with screen.factory() as db:
            row = db.scalar(select(SyncConflict).where(SyncConflict.origin_counter == 707))
            assert row.status == "rejected" and row.decided_by == screen.admin and row.decided_at is not None
        assert "DUP1" not in c.get("/sync/conflicts").text


def test_the_status_page_counts_and_lists_the_rows_this_device_could_not_use(screen):
    """A skipped pull row is named on the status page, not only counted (Main, 9 Dec 2026, decision (ب))."""
    from app.models import AuditLog
    with screen.factory() as db:
        db.add(AuditLog(actor="sync", action="sync_pull_row_skipped", entity_type="employees",
                        entity_id="11111111-1111-4111-8111-111111111111",
                        new_value='{"field": "department_uid", "main_seq": 41, "device": "d1"}',
                        reason="parent_not_found"))
        db.commit()
    with TestClient(app) as c:
        _login(c, screen.admin)
        text = c.get("/sync/status").text
    # The label follows the count now: one row reads "صف واحد مستني", more read "صفوف مستنية". The page counts every
    # skipped row it can see, and the shared database may hold rows other tests left, so the expected wording comes
    # from that count instead of from assuming this test's one row is the only one (Main, 10 Dec 2026).
    with screen.factory() as db:
        waiting = db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "sync_pull_row_skipped"))
    singular, plural = "صف واحد مستني", "صفوف مستنية"
    assert (singular if waiting == 1 else plural) in text
    assert (plural if waiting == 1 else singular) not in text
    assert f"<strong>{waiting}</strong>" in text
    assert "11111111-1111-4111-8111-111111111111" in text
    # It used to pin the refusal code itself on the screen (`parent_not_found`). The screen shows the manager's sentence
    # now and the code never reaches it (Main, 9 Dec 2026); the code is still the stored reason, which the audit keeps.
    from app.sync_skip_labels import skip_reason_sentence
    assert skip_reason_sentence("parent_not_found") in text and "parent_not_found" not in text
    assert "department_uid" in text
    assert "اعرض الصفوف المستنية" in text          # the list is behind a control, not a bare number


def test_an_edit_on_a_deleted_record_offers_accept_only_when_the_device_sent_the_record_copy(screen):
    """Main, 9 Dec 2026 (ج): accept rebuilds the record from the copy the device sent. Without a copy there is nothing
    to rebuild it from, so the button is closed and the row says why."""
    from app.snapshot_codec import encode_snapshot
    with screen.factory() as db:
        db.add(SyncConflict(device_id=screen.asst, origin_counter=711, entity="employees", uid=screen.emp_uid,
                            field="full_name", reason="edit_on_deleted", status="pending",
                            device_new_value="Edited", received_at=datetime.now(timezone.utc),
                            record_snapshot=encode_snapshot("employees", screen.emp_uid,
                                                            {"full_name": "A", "nationality": "Egyptian"}).decode("utf-8")))
        db.add(SyncConflict(device_id=screen.asst, origin_counter=712, entity="employees", uid=screen.emp_uid,
                            field="full_name", reason="edit_on_deleted", status="pending",
                            device_new_value="Edited too", received_at=datetime.now(timezone.utc),
                            record_snapshot=None))
        db.commit()
    with TestClient(app) as c:
        _login(c, screen.admin)
        text = c.get("/sync/conflicts").text
    assert text.count("اقبل قيمة الجهاز") == 2, "the changed field and the conflict with a copy; not the one without"
    assert text.count("الجهاز لم يرسل نسخة من السجل، فلا يمكن إرجاعه.") == 1

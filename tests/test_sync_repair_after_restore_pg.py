"""Mo, 5 Dec 2026 00:46 (through Main, item 51): a secondary device that has been restored stops syncing until it is
paired with the main device again."""
from app.sync_repair import mark_repair_required, repair_required
from tests.test_backup_routes import backup_client  # noqa: F401


def test_a_device_needs_repair_only_after_the_restore_marks_it(backup_client):  # noqa: F811
    with backup_client.test_session_factory() as db:
        assert repair_required(db) is False
        mark_repair_required(db, actor="synthetic", at="2026-12-05T00:46:00+02:00")
        db.commit()
    with backup_client.test_session_factory() as db:
        assert repair_required(db) is True

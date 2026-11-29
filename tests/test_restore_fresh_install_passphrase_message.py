"""A fresh install that set its own passphrase must get the wrong-passphrase error, not an integrity error.

Real encrypted archive (pg_dump / pg_restore required, disposable PG database)."""
import shutil

import pytest
from sqlalchemy import text

from app import backup_workflow as b
from app.backup_crypto import SETTING_KEY, WrongPassphraseError, WrongPassphraseOrArchiveError, set_passphrase
from app.db import SessionLocal
from app.models import SystemSetting

pytestmark = pytest.mark.skipif(
    not (shutil.which("pg_dump") and shutil.which("pg_restore")), reason="PostgreSQL client tools required"
)

@pytest.fixture(autouse=True)
def leave_shared_test_database_as_found():
    """These tests commit real rows (backup runs, settings, audit) and restore a real archive into the shared
    test database. Put every touched table back to what it held before, so later PostgreSQL tests that need
    empty identity/backup tables (test_g5t_restore_security_real_pg) are not affected. audit_logs rows are
    immutable by trigger, so only rows above the pre-test highest id are removed, with triggers bypassed."""
    ident = ("recovery_codes", "admin_sessions", "admin_accounts", "departments")
    with SessionLocal() as db:
        audit_floor = db.execute(text("SELECT COALESCE(MAX(id), 0) FROM audit_logs")).scalar()
        runs_floor = db.execute(text("SELECT COALESCE(MAX(id), 0) FROM backup_runs")).scalar()
        settings = [tuple(r) for r in db.execute(text("SELECT key, value, updated_by FROM system_settings"))]
        empty = [t for t in ident if not db.execute(text(f"SELECT count(*) FROM {t}")).scalar()]
    try:
        yield
    finally:
        with SessionLocal.begin() as db:
            db.execute(text("SET LOCAL session_replication_role = replica"))  # bypass immutability / sole-admin triggers
            for t in empty:
                db.execute(text(f"DELETE FROM {t}"))
            db.execute(text("DELETE FROM backup_runs WHERE id > :f"), {"f": runs_floor})
            db.execute(text("DELETE FROM system_settings"))
            for key, value, updated_by in settings:
                db.execute(text("INSERT INTO system_settings (key, value, updated_by) VALUES (:k, :v, :u)"),
                           {"k": key, "v": value, "u": updated_by})
            db.execute(text("DELETE FROM audit_logs WHERE id > :floor"), {"floor": audit_floor})


OLD1 = "synthetic-old-install-one"
OLD2 = "synthetic-old-install-two"
FRESH = "synthetic-fresh-install-own"


def test_fresh_install_own_passphrase_gets_wrong_passphrase_error(tmp_path, monkeypatch):
    root = tmp_path / "backups"
    root.mkdir()
    photos = tmp_path / "photos"
    photos.mkdir()
    monkeypatch.setattr(b, "PHOTO_DIRECTORY", photos)
    monkeypatch.setattr(b, "LEGACY_EVIDENCE_DIRECTORY", tmp_path / "legacy")
    original = b.validate_backup_root
    monkeypatch.setattr(b, "validate_backup_root", lambda v, require_external=True: original(v, require_external=False))
    saved_record = None
    with SessionLocal() as db:
        previous = db.get(SystemSetting, SETTING_KEY)
        saved_record = previous.value if previous is not None else None
    try:
        with SessionLocal.begin() as db:
            db.merge(SystemSetting(key="backup_root", value=str(root), updated_by="synthetic"))
            db.query(SystemSetting).filter(SystemSetting.key == SETTING_KEY).delete()
            set_passphrase(db, OLD1, "synthetic")
            b.export_key_file(db)
        with SessionLocal.begin() as db:
            run = b.create_backup(db, "manual", "synthetic")
            assert run.status == "success", run.error_message
            archive, sha = run.archive_path, run.sha256
        with SessionLocal.begin() as db:
            set_passphrase(db, OLD2, "synthetic", current_passphrase=OLD1)
            b.export_key_file(db)
        # Fresh install: its own passphrase and its own new data key.
        with SessionLocal.begin() as db:
            db.query(SystemSetting).filter(SystemSetting.key == SETTING_KEY).delete()
            set_passphrase(db, FRESH, "synthetic")
            b.export_key_file(db)
        with pytest.raises(WrongPassphraseOrArchiveError) as caught:
            b.restore_backup(archive, sha, actor="synthetic", reason="synthetic", passphrase=FRESH)
        assert "أو ملف النسخة تالف" in str(caught.value)
        assert isinstance(caught.value, WrongPassphraseError)
        # A passphrase that opens no key at all keeps the plain wrong-passphrase error.
        with pytest.raises(WrongPassphraseError) as typo:
            b.restore_backup(archive, sha, actor="synthetic", reason="synthetic", passphrase="synthetic-typo-nothing")
        assert not isinstance(typo.value, WrongPassphraseOrArchiveError)
        # The old install's newest passphrase still restores it.
        result = b.restore_backup(archive, sha, actor="synthetic", reason="synthetic", passphrase=OLD2)
        assert result["archive_sha256"] == sha
    finally:
        with SessionLocal.begin() as db:
            db.query(SystemSetting).filter(SystemSetting.key == SETTING_KEY).delete()
            if saved_record is not None:
                db.add(SystemSetting(key=SETTING_KEY, value=saved_record, updated_by="synthetic"))


def test_without_key_files_the_old_failure_path_is_unchanged(tmp_path, monkeypatch):
    """No key records beside the backups: nothing says "wrong passphrase" here, the archive check reports."""
    root = tmp_path / "backups"
    root.mkdir()
    photos = tmp_path / "photos"
    photos.mkdir()
    monkeypatch.setattr(b, "PHOTO_DIRECTORY", photos)
    monkeypatch.setattr(b, "LEGACY_EVIDENCE_DIRECTORY", tmp_path / "legacy")
    original = b.validate_backup_root
    monkeypatch.setattr(b, "validate_backup_root", lambda v, require_external=True: original(v, require_external=False))
    with SessionLocal() as db:
        previous = db.get(SystemSetting, SETTING_KEY)
        saved_record = previous.value if previous is not None else None
    try:
        with SessionLocal.begin() as db:
            db.merge(SystemSetting(key="backup_root", value=str(root), updated_by="synthetic"))
            db.query(SystemSetting).filter(SystemSetting.key == SETTING_KEY).delete()
            set_passphrase(db, OLD1, "synthetic")
        with SessionLocal.begin() as db:
            run = b.create_backup(db, "manual", "synthetic")
            assert run.status == "success", run.error_message
            archive, sha = run.archive_path, run.sha256
        for path in root.glob("backup_encryption_key*"):
            path.unlink()
        with SessionLocal.begin() as db:
            db.query(SystemSetting).filter(SystemSetting.key == SETTING_KEY).delete()
            set_passphrase(db, FRESH, "synthetic")
        for path in root.glob("backup_encryption_key*"):
            path.unlink()
        with pytest.raises(ValueError) as caught:
            b.restore_backup(archive, sha, actor="synthetic", reason="synthetic", passphrase=FRESH)
        assert not isinstance(caught.value, WrongPassphraseError)
    finally:
        with SessionLocal.begin() as db:
            db.query(SystemSetting).filter(SystemSetting.key == SETTING_KEY).delete()
            if saved_record is not None:
                db.add(SystemSetting(key=SETTING_KEY, value=saved_record, updated_by="synthetic"))

"""The backup track on the machine's own disk: default folder, space figures, export with the key, confirmed cleanup.

Mo, 7 Dec 2026 through Main: there is no always-connected external drive. Backups go to a folder on the internal
disk, the page shows the target and the free space, a backup leaves for a flash drive only when he asks for it, and
nothing is deleted without his confirmation (Main, 7 Dec 2026 2:50 PM took automatic deletion out). Synthetic data
only: the archives here are small files, not real backups.
"""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import backup_workflow as bw
from app.db import Base
from app.models import BackupRun, SystemSetting


@pytest.fixture()
def db(tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


def _root(tmp_path, name="backups"):
    root = tmp_path / name
    root.mkdir(parents=True)
    return root


def _archive(root, name="verified_backup.zip.enc", payload=b"synthetic archive bytes", minutes_ago=0):
    path = root / name
    path.write_bytes(payload)
    return path


def _run(db, archive: Path, *, status="success", minutes_ago=0, backup_type="manual"):
    created = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc) - timedelta(minutes=minutes_ago)
    run = BackupRun(
        backup_type=backup_type,
        status=status,
        archive_path=str(archive) if status == "success" else None,
        sha256=bw.sha256_file(archive) if archive.exists() and status == "success" else None,
        size_bytes=archive.stat().st_size if archive.exists() and status == "success" else 0,
        created_at=created,
        verified_at=created if status == "success" else None,
        initiated_by="synthetic-admin",
    )
    db.add(run)
    db.commit()
    return run


def test_the_machines_own_disk_is_a_valid_backup_target(tmp_path):
    """The old rule refused the application's drive; that is superseded (Mo, 7 Dec 2026 through Main)."""
    target = tmp_path / "on_the_same_disk" / "backups"
    result = bw.validate_backup_root(str(target))
    assert result == target.resolve()
    assert result.is_dir()


def test_a_relative_path_is_still_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="absolute"):
        bw.validate_backup_root("relative/backups")
    assert not (tmp_path / "relative").exists()


def test_an_unconfigured_install_backs_up_into_the_default_folder(db, tmp_path, monkeypatch):
    default = tmp_path / "default-backups"
    monkeypatch.setattr(bw, "default_backup_root", lambda: default)
    assert bw.effective_backup_root(db) == default
    assert bw.get_backup_root(db) is None

    chosen = tmp_path / "chosen"
    db.add(SystemSetting(key=bw.BACKUP_SETTING_KEY, value=str(chosen), updated_by="test"))
    db.commit()
    assert bw.effective_backup_root(db) == chosen


def test_the_default_folder_is_named_for_the_hotel_and_sits_outside_the_program_folder():
    default = bw.default_backup_root()
    assert default.name == bw.DEFAULT_BACKUP_FOLDER_NAME
    assert Path(bw.PROJECT_ROOT) not in default.parents


def test_space_and_usage_are_reported(db, tmp_path):
    root = _root(tmp_path)
    _run(db, _archive(root, "one.zip.enc", b"x" * 1200, minutes_ago=30), minutes_ago=30)
    _run(db, _archive(root, "two.zip.enc", b"y" * 800), minutes_ago=0)

    used, count = bw.backup_usage(db)
    assert (used, count) == (2000, 2)
    free = bw.free_space_bytes(root)
    assert free is not None and free > 0
    assert bw.is_low_space(bw.FREE_SPACE_WARNING_BYTES - 1) is True
    assert bw.is_low_space(bw.FREE_SPACE_WARNING_BYTES) is False
    assert bw.is_low_space(None) is False


def test_a_run_whose_archive_was_removed_is_not_counted(db, tmp_path):
    root = _root(tmp_path)
    kept = _archive(root, "kept.zip.enc", b"k" * 100)
    gone = _archive(root, "gone.zip.enc", b"g" * 50)
    _run(db, kept)
    _run(db, gone, minutes_ago=10)
    gone.unlink()
    assert bw.backup_usage(db) == (100, 1)


def test_export_copies_the_archive_and_the_key_file_into_one_dated_folder(db, tmp_path, monkeypatch):
    root = _root(tmp_path)
    monkeypatch.setattr(bw, "default_backup_root", lambda: root)
    archive = _archive(root, payload=b"synthetic archive bytes")
    (root / bw.KEY_FILE_NAME).write_text('{"synthetic": "key record"}', encoding="utf-8")
    monkeypatch.setattr(bw, "has_passphrase", lambda session: True)
    run = _run(db, archive)

    destination = tmp_path / "flash"
    destination.mkdir()
    folder = bw.export_backup_folder(db, run.id, str(destination))

    assert folder.parent == destination
    assert folder.name.startswith("backup-2026-12-07")
    assert (folder / archive.name).read_bytes() == archive.read_bytes()
    # The archive alone cannot be restored, so the key file travels with it.
    assert (folder / bw.KEY_FILE_NAME).read_text(encoding="utf-8") == '{"synthetic": "key record"}'


def test_export_refuses_when_the_key_file_is_missing(db, tmp_path, monkeypatch):
    root = _root(tmp_path)
    monkeypatch.setattr(bw, "default_backup_root", lambda: root)
    monkeypatch.setattr(bw, "has_passphrase", lambda session: True)
    run = _run(db, _archive(root))
    destination = tmp_path / "flash"
    destination.mkdir()

    with pytest.raises(ValueError, match="key_file_missing"):
        bw.export_backup_folder(db, run.id, str(destination))
    assert list(destination.iterdir()) == []


def test_export_refuses_a_destination_that_is_not_an_existing_absolute_folder(db, tmp_path, monkeypatch):
    root = _root(tmp_path)
    monkeypatch.setattr(bw, "default_backup_root", lambda: root)
    monkeypatch.setattr(bw, "has_passphrase", lambda session: False)
    run = _run(db, _archive(root))

    with pytest.raises(ValueError, match="destination_not_absolute"):
        bw.export_backup_folder(db, run.id, "flash")
    with pytest.raises(ValueError, match="destination_missing"):
        bw.export_backup_folder(db, run.id, str(tmp_path / "not-there"))


def test_a_deletion_needs_the_exact_file_name_and_never_takes_the_newest_backup(db, tmp_path):
    root = _root(tmp_path)
    older = _archive(root, "older.zip.enc", b"o" * 10)
    newer = _archive(root, "newer.zip.enc", b"n" * 10)
    older_run = _run(db, older, minutes_ago=60)
    newer_run = _run(db, newer, minutes_ago=0)

    with pytest.raises(ValueError, match="confirmation_mismatch"):
        bw.delete_backup_archive(db, older_run.id, "older")
    assert older.is_file()

    with pytest.raises(ValueError, match="newest_backup"):
        bw.delete_backup_archive(db, newer_run.id, "newer.zip.enc")
    assert newer.is_file()

    bw.delete_backup_archive(db, older_run.id, "older.zip.enc")
    assert not older.is_file()
    db.refresh(older_run)
    assert older_run.status == "deleted" and older_run.archive_path is None
    # The newest verified backup is still there and still restorable.
    assert newer.is_file()
    db.refresh(newer_run)
    assert newer_run.status == "success" and newer_run.archive_path == str(newer)


def test_startup_sends_the_stale_notice_through_notify_if_stale(monkeypatch):
    import app.main as main

    calls = []
    monkeypatch.setattr(main, "notify_if_stale", lambda session: calls.append(True) or True)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        from sqlalchemy.orm import sessionmaker
        factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        monkeypatch.setattr(main, "SessionLocal", factory)
        main._startup_backup_alert()
        assert calls == [True]
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_startup_never_breaks_on_a_failing_alert(monkeypatch):
    import app.main as main

    def boom(session):
        raise RuntimeError("telegram unreachable")

    monkeypatch.setattr(main, "notify_if_stale", boom)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        from sqlalchemy.orm import sessionmaker
        monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine, autoflush=False, autocommit=False))
        main._startup_backup_alert()  # must not raise: alerting never breaks startup
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()

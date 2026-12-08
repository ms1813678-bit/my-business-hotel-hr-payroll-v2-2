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


def _encrypted_install(db, tmp_path, root, passphrase="synthetic-passphrase-for-tests"):
    """A real encryption record plus a real encrypted archive in the backup folder."""
    from app.backup_crypto import encrypt_file, load_data_key, set_passphrase

    db.add(SystemSetting(key=bw.BACKUP_SETTING_KEY, value=str(root), updated_by="test"))
    db.commit()
    set_passphrase(db, passphrase, "synthetic-admin")
    data_key = load_data_key(db)
    plain = tmp_path / "payload.zip"
    plain.write_bytes(b"synthetic archive bytes")
    archive = root / "verified_backup.zip.enc"
    encrypt_file(data_key, plain, archive)
    return data_key, archive


def test_export_copies_the_archive_and_every_key_record_into_one_dated_folder(db, tmp_path, monkeypatch):
    from app.backup_crypto import encrypted_archive_accepts_key

    root = _root(tmp_path)
    monkeypatch.setattr(bw, "default_backup_root", lambda: root)
    data_key, archive = _encrypted_install(db, tmp_path, root)
    bw.export_key_file(db)
    preserved = root / f"{bw.PRESERVED_KEY_FILE_PREFIX}2026-12-01.json"
    preserved.write_text('{"version": 1, "wrapped_key": "synthetic-preserved"}', encoding="utf-8")
    run = _run(db, archive)

    destination = tmp_path / "flash"
    destination.mkdir()
    folder = bw.export_backup_folder(db, run.id, str(destination))

    assert folder.parent == destination
    assert folder.name.startswith("backup-2026-12-07")
    assert (folder / archive.name).read_bytes() == archive.read_bytes()
    # The archive alone cannot be restored, so the key travels with it, and so does every record the restore tries:
    # an older archive is opened by its own preserved record, not by the canonical one (reviewer3 on 438ce82).
    assert (folder / bw.KEY_FILE_NAME).is_file()
    assert (folder / preserved.name).read_text(encoding="utf-8") == preserved.read_text(encoding="utf-8")
    # The folder really restores: the copied key opens the copied archive.
    assert encrypted_archive_accepts_key(data_key, folder / archive.name)


def test_export_copies_every_key_record_when_the_current_key_does_not_open_the_archive(db, tmp_path, monkeypatch):
    """An archive from a previous installation still travels, with every record a restore would try.

    The refusal this test used to pin took away the only copy that leaves the machine, and restoring in place is no
    replacement for a machine that is lost: the preserved record inside the folder may open the archive, and the page
    says it was made with an older key (Main, 8 Dec 2026, correcting that refusal).
    """
    import os

    from app.backup_crypto import encrypt_file

    root = _root(tmp_path)
    monkeypatch.setattr(bw, "default_backup_root", lambda: root)
    _data_key, archive = _encrypted_install(db, tmp_path, root)
    bw.export_key_file(db)
    preserved = root / f"{bw.PRESERVED_KEY_FILE_PREFIX}2026-12-01.json"
    preserved.write_text('{"version": 1, "wrapped_key": "synthetic-preserved"}', encoding="utf-8")
    # The archive was written under a data key this install no longer holds.
    other_key = bytes.fromhex(os.urandom(32).hex())
    plain = tmp_path / "older.zip"
    plain.write_bytes(b"an archive from a previous installation")
    older = root / "older_backup.zip.enc"
    encrypt_file(other_key, plain, older)
    run = _run(db, older)
    destination = tmp_path / "flash"
    destination.mkdir()

    folder = bw.export_backup_folder(db, run.id, str(destination))
    assert (folder / older.name).read_bytes() == older.read_bytes()
    assert (folder / bw.KEY_FILE_NAME).is_file()
    assert (folder / preserved.name).read_text(encoding="utf-8") == preserved.read_text(encoding="utf-8")
    assert archive.is_file()


def test_export_refuses_when_the_key_file_is_missing(db, tmp_path, monkeypatch):
    root = _root(tmp_path)
    monkeypatch.setattr(bw, "default_backup_root", lambda: root)
    _data_key, archive = _encrypted_install(db, tmp_path, root)
    run = _run(db, archive)
    destination = tmp_path / "flash"
    destination.mkdir()

    with pytest.raises(ValueError, match="key_file_missing"):
        bw.export_backup_folder(db, run.id, str(destination))
    assert list(destination.iterdir()) == []


def test_export_copies_a_plain_archive_without_a_key_file(db, tmp_path, monkeypatch):
    root = _root(tmp_path)
    monkeypatch.setattr(bw, "default_backup_root", lambda: root)
    archive = _archive(root, "verified_backup.zip", b"plain archive bytes")
    run = _run(db, archive)
    destination = tmp_path / "flash"
    destination.mkdir()

    folder = bw.export_backup_folder(db, run.id, str(destination))
    assert (folder / archive.name).read_bytes() == archive.read_bytes()
    assert not (folder / bw.KEY_FILE_NAME).exists()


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


def test_a_deletion_cannot_take_the_last_file_when_the_newest_row_s_file_is_gone(db, tmp_path):
    """The guard counts files, not rows: a newest row whose file was removed protects nothing (reviewer3, 438ce82)."""
    root = _root(tmp_path)
    kept = _archive(root, "kept.zip.enc", b"k" * 10)
    vanished = _archive(root, "vanished.zip.enc", b"v" * 10)
    kept_run = _run(db, kept, minutes_ago=60)
    vanished_run = _run(db, vanished, minutes_ago=0)
    vanished.unlink()

    with pytest.raises(ValueError, match="newest_backup"):
        bw.delete_backup_archive(db, kept_run.id, "kept.zip.enc")
    assert kept.is_file()
    db.refresh(kept_run)
    assert kept_run.status == "success" and kept_run.archive_path == str(kept)
    assert vanished_run.status == "success"


def test_a_deletion_says_the_restore_copy_is_what_stands_in_the_way(db, tmp_path):
    """A pre-restore copy can be the newest file while the list still looks led by a daily backup (reviewer3, 438ce82)."""
    root = _root(tmp_path)
    daily = _archive(root, "daily.zip.enc", b"d" * 10)
    restore_copy = _archive(root, "pre_restore.zip.enc", b"r" * 10)
    daily_run = _run(db, daily, minutes_ago=30)
    restore_run = _run(db, restore_copy, minutes_ago=0, backup_type="pre_restore")

    with pytest.raises(ValueError, match="newest_restore_copy"):
        bw.delete_backup_archive(db, restore_run.id, "pre_restore.zip.enc")
    assert restore_copy.is_file()
    # The daily backup is not the newest file, so it can still be deleted.
    bw.delete_backup_archive(db, daily_run.id, "daily.zip.enc")
    assert not daily.is_file()
    assert restore_copy.is_file()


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

# ---- C:\HotelHR holds the program, the database and the backups (Mo, 22 Nov 2026 19:27, through Main 8 Dec 2026) ----

def test_on_windows_the_default_folder_is_the_hotel_backup_folder(tmp_path, monkeypatch):
    hotel = (tmp_path / "HotelHR").resolve()
    monkeypatch.setattr(bw, "IS_WINDOWS", True)
    monkeypatch.setattr(bw, "HOTEL_FOLDER", hotel)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    root = bw.default_backup_root()
    assert root == hotel / "backups" and root.is_dir()
    assert bw.default_backup_root_fell_back() is False


def test_a_hotel_folder_that_cannot_be_written_falls_back_to_local_data_and_says_so(tmp_path, monkeypatch):
    blocked = tmp_path / "HotelHR"
    blocked.write_text("a file where the folder should be", encoding="utf-8")
    monkeypatch.setattr(bw, "IS_WINDOWS", True)
    monkeypatch.setattr(bw, "HOTEL_FOLDER", blocked)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert bw.default_backup_root() == tmp_path / "local" / bw.DEFAULT_BACKUP_FOLDER_NAME
    assert bw.default_backup_root_fell_back() is True


def test_the_default_folder_sits_outside_the_program_folder():
    """Windows backs up into C:\HotelHR\backups (pinned above, Mo 22 Nov 2026 19:27); elsewhere the hotel-named folder.

    This used to assert the hotel-named folder on every platform, which stopped being true when the Windows default
    became the hotel folder itself, and it only failed on a Windows runner (CI run 47981602705 on 0c65975).
    """
    default = bw.default_backup_root()
    if not bw.IS_WINDOWS:
        assert default.name == bw.DEFAULT_BACKUP_FOLDER_NAME
    assert Path(bw.PROJECT_ROOT) not in default.parents


def test_a_database_outside_the_hotel_folder_is_reported_and_one_inside_is_not(tmp_path, monkeypatch):
    hotel = (tmp_path / "HotelHR").resolve()
    monkeypatch.setattr(bw, "IS_WINDOWS", True)
    monkeypatch.setattr(bw, "HOTEL_FOLDER", hotel)
    monkeypatch.setattr(bw, "database_data_directory", lambda db: tmp_path / "pgdata")
    assert bw.database_outside_hotel_folder(None) is True
    monkeypatch.setattr(bw, "database_data_directory", lambda db: hotel / "pgdata")
    assert bw.database_outside_hotel_folder(None) is False
    monkeypatch.setattr(bw, "database_data_directory", lambda db: None)
    assert bw.database_outside_hotel_folder(None) is False


def test_every_arabic_string_on_the_backup_page_translates_into_clean_english_and_chinese():
    r"""Three-language purity: the two C:\HotelHR warnings and the "تحذير:" label included."""
    import re
    from app.i18n import translate_text

    template = Path(bw.__file__).resolve().parent / "templates" / "backup.html"
    source = re.sub(r"\{%.*?%\}|\{\{.*?\}\}", "|", template.read_text(encoding="utf-8"), flags=re.S)
    arabic = re.compile("[\u0600-\u06FF]")
    nodes = set()
    for chunk in re.findall(r">([^<>]+)<", source):
        for part in chunk.split("|"):
            part = " ".join(part.split())
            if arabic.search(part):
                nodes.add(part)
    assert "مجلد C:\\HotelHR\\backups غير قابل للكتابة، فالنسخ تُحفظ الآن في مجلد بيانات المستخدم. راجع صلاحيات C:\\HotelHR أو اضبط مجلد النسخ يدويًا." in nodes
    assert "مجلد بيانات قاعدة البيانات (PostgreSQL) ليس داخل C:\\HotelHR. البرنامج يعمل عادي، لكن صلاحيات ويندوز اللي بتحمي المجلد مش شاملة قاعدة البيانات." in nodes
    missing = sorted(node for node in nodes if translate_text(node, "en") == node or translate_text(node, "zh") == node)
    assert missing == [], missing
    dirty = sorted(node for node in nodes if arabic.search(translate_text(node, "en")) or arabic.search(translate_text(node, "zh")))
    assert dirty == [], dirty

"""Backup administration routes require the single HR administrator and CSRF."""
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app
from app.models import AdminAccount, BackupRun
from app.security import hash_password
from app.backup_crypto import set_passphrase
from tests.shared_test_db import file_backed_engine


@pytest.fixture()
def backup_client(monkeypatch, tmp_path):
    # A file per test, not one shared in-memory connection: the application's own threads share this
    # factory and their rollback used to wipe the rows a fixture was still writing (tests/shared_test_db.py).
    engine = file_backed_engine(tmp_path, "test_backup_routes.db")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)
    with factory() as db:
        db.add(AdminAccount(
            username="backup-admin",
            password_hash=hash_password("Backup-Test-Password-123!"),
            active=True,
        ))
        db.commit()

    def override_get_db():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.main.SessionLocal", factory)
    try:
        with TestClient(app) as client:
            client.test_session_factory = factory
            yield client
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def csrf(response):
    match = re.search(r'name="csrf_token" value="([^"]+)"', response.text)
    assert match
    return match.group(1)


def login(client):
    page = client.get("/login")
    response = client.post(
        "/login",
        data={
            "username": "backup-admin",
            "password": "Backup-Test-Password-123!",
            "csrf_token": csrf(page),
        },
        follow_redirects=False,
    )
    assert response.status_code == 303


def test_backup_page_and_mutations_are_admin_and_csrf_protected(backup_client):
    client = backup_client
    assert client.get("/settings/backup").status_code == 401
    assert client.post("/settings/backup/create", data={}).status_code == 403
    login(client)
    page = client.get("/settings/backup")
    assert page.status_code == 200
    # Writer default, not verified against Mo's messages (November 2026): no automatic retention deletion at all.
    assert "40 يومًا" not in page.text
    assert "365 يومًا" not in page.text
    assert "لا تُحذف أي نسخة تلقائيًا" in page.text


def test_manual_backup_without_a_chosen_folder_succeeds_into_the_default_one(backup_client, tmp_path, monkeypatch):
    """Mo, 7 Dec 2026: no chosen folder means the default folder, and the run finishes there.

    The PostgreSQL tools are stubbed so this run reaches the end on purpose: CI showed it succeeding where pg_dump
    exists, and a test that only passes on a machine without those tools proves nothing (8 Dec 2026).
    """
    import subprocess
    import sys

    from app import backup_workflow

    default_root = tmp_path / "default-backups"
    monkeypatch.setattr(backup_workflow, "default_backup_root", lambda: default_root)
    monkeypatch.setattr(backup_workflow, "_find_pg_tool", lambda name: sys.executable)

    def fake_run(command, env, *, cwd=None):
        if "--file" in command:
            Path(command[command.index("--file") + 1]).write_bytes(b"synthetic pg_dump archive")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(backup_workflow, "_run", fake_run)
    client = backup_client
    login(client)
    with client.test_session_factory() as db:
        set_passphrase(db, "synthetic-backup-passphrase", actor="test")
        db.commit()
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/create",
        data={"csrf_token": token, "backup_type": "manual"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "success=backup" in response.headers["location"]
    with client.test_session_factory() as db:
        run = db.scalar(select(BackupRun))
        assert run.status == "success", run.error_message
        assert Path(run.archive_path).is_file() and default_root in Path(run.archive_path).parents


def test_manual_backup_without_a_chosen_folder_says_why_when_the_postgresql_tools_are_missing(
        backup_client, tmp_path, monkeypatch):
    """The other half: a machine without the PostgreSQL tools gets its own sentence, never a missing-drive one."""
    from app import backup_workflow

    default_root = tmp_path / "default-backups"
    monkeypatch.setattr(backup_workflow, "default_backup_root", lambda: default_root)

    def no_tools(name):
        raise FileNotFoundError(f"{name} was not found. Install PostgreSQL client tools and add them to PATH.")

    monkeypatch.setattr(backup_workflow, "_find_pg_tool", no_tools)
    client = backup_client
    login(client)
    with client.test_session_factory() as db:
        set_passphrase(db, "synthetic-backup-passphrase", actor="test")
        db.commit()
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/create",
        data={"csrf_token": token, "backup_type": "manual"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=backup" in response.headers["location"]
    with client.test_session_factory() as db:
        run = db.scalar(select(BackupRun))
        assert run.status == "failed"
        assert "pg_dump was not found" in (run.error_message or "")
        assert "external backup drive" not in (run.error_message or "")
    # The run reached the default folder and tried to write there, which is what "no drive configured" used to block.
    assert default_root.is_dir()
    page = client.get("/settings/backup?error=backup")
    assert "فشل إنشاء النسخة الاحتياطية" in page.text


def test_the_page_names_the_target_shows_the_room_left_and_offers_export_and_cleanup(
        backup_client, tmp_path, monkeypatch):
    """Mo, 7 Dec 2026: the page names the folder on the machine's own disk and how much room is left."""
    from datetime import datetime, timezone

    from app import backup_workflow

    default_root = tmp_path / "default-backups"
    monkeypatch.setattr(backup_workflow, "default_backup_root", lambda: default_root)
    client = backup_client
    login(client)
    archive = tmp_path / "verified_backup.zip.enc"
    archive.write_bytes(b"synthetic archive")
    with client.test_session_factory() as db:
        set_passphrase(db, "synthetic-backup-passphrase", actor="test")
        db.add(BackupRun(backup_type="manual", status="success", archive_path=str(archive), sha256="a" * 64,
                         size_bytes=archive.stat().st_size, created_at=datetime.now(timezone.utc),
                         verified_at=datetime.now(timezone.utc), initiated_by="test"))
        db.commit()

    page = client.get("/settings/backup")
    assert page.status_code == 200
    text = page.text
    assert str(default_root) in text, "the page must name the folder backups go to"
    assert "المساحة الحرة على الوجهة" in text and "عدد النسخ" in text
    assert 'action="/settings/backup/export"' in text
    assert 'action="/settings/backup/delete"' in text
    # The old rule's sentence asked for a different drive; it is gone from the page the clerk reads.
    assert "قرص خارجي مختلف عن قرص تشغيل النظام" not in text


def test_restore_requires_the_loss_confirmation_and_reason(backup_client):
    client = backup_client
    login(client)
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/restore",
        data={
            "csrf_token": token,
            "backup_id": "1",
            "lost_acknowledged": "WRONG",
            "reason": "Synthetic restore validation",
            "current_password": "Backup-Test-Password-123!",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=confirm" in response.headers["location"]


def test_manual_backup_requires_configured_encryption(backup_client):
    client = backup_client
    login(client)
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/create",
        data={"csrf_token": token, "backup_type": "manual"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=passphrase_required" in response.headers["location"]
    with client.test_session_factory() as db:
        assert db.scalar(select(BackupRun)) is None


def test_restore_requires_configured_encryption(backup_client):
    client = backup_client
    login(client)
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/restore",
        data={
            "csrf_token": token,
            "backup_id": "1",
            "lost_acknowledged": "1",
            "reason": "Synthetic restore validation",
            "current_password": "Backup-Test-Password-123!",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "error=passphrase_required" in response.headers["location"]


def _fabricate_backup_archive(path, backup_type, created_at):
    import hashlib as hashlib_mod
    import json as json_mod
    import zipfile

    database_dump = b"synthetic PostgreSQL custom-format dump bytes"
    manifest = {
        "format_version": 1,
        "application": "M.Y. Business Hotel HR & Payroll System",
        "backup_type": backup_type,
        "created_at": created_at.isoformat(),
        "database_sha256": hashlib_mod.sha256(database_dump).hexdigest(),
        "employee_photos_sha256": hashlib_mod.sha256(b"").hexdigest(),
        "employee_photo_count": 0,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("database.dump", database_dump)
        archive.writestr("manifest.json", json_mod.dumps(manifest))
    return path


def _standalone_record_and_key(passphrase):
    from sqlalchemy.orm import Session as _Session

    from app.backup_crypto import export_public_record, load_data_key, set_passphrase

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with _Session(engine) as db:
        set_passphrase(db, passphrase, actor="test")
        db.commit()
        record = export_public_record(db)
        key = load_data_key(db)
    engine.dispose()
    return record, key


def test_restore_route_uses_preserved_key_record(backup_client, tmp_path, monkeypatch):
    """Full HTTP restore path: the install's own record cannot open another
    install's archive; the preserved record on the shared drive can."""
    import hashlib as hashlib_mod
    import json as jsonlib
    from datetime import datetime, timezone
    from pathlib import Path

    from app import backup_workflow
    from app.backup_crypto import encrypt_file
    from app.backup_workflow import sha256_file
    from app.models import SystemSetting

    client = backup_client
    factory = client.test_session_factory
    backup_root = tmp_path / "shared-backups"
    backup_root.mkdir()

    record_a, key_a = _standalone_record_and_key("synthetic-passphrase-alice")
    plain = _fabricate_backup_archive(
        tmp_path / "plain.zip", "manual", datetime(2026, 11, 7, tzinfo=timezone.utc)
    )
    archive = backup_root / "manual" / "archived.zip.enc"
    archive.parent.mkdir(parents=True, exist_ok=True)
    encrypt_file(key_a, plain, archive)

    # Target install B: own passphrase (required by the route gate), shared root.
    with factory.begin() as db:
        set_passphrase(db, "synthetic-passphrase-bob", actor="backup-admin")
        db.add(SystemSetting(key="backup_root", value=str(backup_root), updated_by="backup-admin"))
        run = BackupRun(
            backup_type="manual",
            status="success",
            archive_path=str(archive),
            sha256=sha256_file(archive),
            size_bytes=archive.stat().st_size,
            created_at=datetime(2026, 11, 7, tzinfo=timezone.utc),
            initiated_by="backup-admin",
        )
        db.add(run)
        db.flush()
        backup_id = run.id

    # Shared drive state: canonical holds B's record; A's record is preserved.
    record_b, _ = _standalone_record_and_key("synthetic-passphrase-bob")
    (backup_root / "backup_encryption_key.json").write_text(jsonlib.dumps(record_b), encoding="utf-8")
    digest = hashlib_mod.sha256(record_a["wrapped_key"].encode("utf-8")).hexdigest()[:8]
    (backup_root / f"backup_encryption_key.prev-{digest}.json").write_text(
        jsonlib.dumps(record_a), encoding="utf-8"
    )

    snap = _fabricate_backup_archive(
        backup_root / "pre_restore" / "snap.zip", "pre_restore",
        datetime(2026, 11, 8, tzinfo=timezone.utc),
    )

    def fake_create_backup(db, backup_type, actor):
        run = BackupRun(
            backup_type=backup_type,
            status="success",
            archive_path=str(snap),
            sha256=sha256_file(snap),
            size_bytes=snap.stat().st_size,
            created_at=datetime(2026, 11, 8, tzinfo=timezone.utc),
            initiated_by=actor,
        )
        db.add(run)
        db.flush()
        return run

    captured = []

    def fake_restore(path, root, expected_sha256=None, data_key=None, **kwargs):
        captured.append((Path(path).name, data_key))

    monkeypatch.setattr("app.db.SessionLocal", factory)
    monkeypatch.setattr(backup_workflow, "create_backup", fake_create_backup)
    monkeypatch.setattr(backup_workflow, "_restore_archive_contents", fake_restore)

    login(client)
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/restore",
        data={
            "csrf_token": token,
            "backup_id": str(backup_id),
            "lost_acknowledged": "1",
            "reason": "Synthetic HTTP restore via preserved key record",
            "passphrase": "synthetic-passphrase-alice",
            "current_password": "Backup-Test-Password-123!",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/login?restored=1"
    # The preserved record's key opened the archive, not the canonical record's.
    assert captured[0] == (archive.name, key_a)


def test_restore_route_names_both_causes_when_only_own_passphrase_is_typed(backup_client, tmp_path, monkeypatch):
    """The install's own passphrase opens none of the key records beside another
    install's archive: the page says the passphrase is wrong OR the file is damaged."""
    from datetime import datetime, timezone

    from app import backup_workflow
    from app.backup_crypto import encrypt_file
    from app.backup_workflow import sha256_file
    from app.models import SystemSetting

    client = backup_client
    factory = client.test_session_factory
    backup_root = tmp_path / "shared-backups"
    backup_root.mkdir()
    record_a, key_a = _standalone_record_and_key("synthetic-passphrase-alice")
    plain = _fabricate_backup_archive(tmp_path / "plain.zip", "manual", datetime(2026, 11, 7, tzinfo=timezone.utc))
    archive = backup_root / "manual" / "archived.zip.enc"
    archive.parent.mkdir(parents=True, exist_ok=True)
    encrypt_file(key_a, plain, archive)
    with factory.begin() as db:
        set_passphrase(db, "synthetic-passphrase-bob", actor="backup-admin")
        db.add(SystemSetting(key="backup_root", value=str(backup_root), updated_by="backup-admin"))
        run = BackupRun(
            backup_type="manual", status="success", archive_path=str(archive),
            sha256=sha256_file(archive), size_bytes=archive.stat().st_size,
            created_at=datetime(2026, 11, 7, tzinfo=timezone.utc), initiated_by="backup-admin",
        )
        db.add(run)
        db.flush()
        backup_id = run.id
    import json as jsonlib
    (backup_root / "backup_encryption_key.json").write_text(jsonlib.dumps(record_a), encoding="utf-8")

    def should_not_run(*args, **kwargs):
        raise AssertionError("restore must not start")

    monkeypatch.setattr("app.db.SessionLocal", factory)
    monkeypatch.setattr(backup_workflow, "_restore_archive_contents", should_not_run)
    login(client)
    token = csrf(client.get("/settings/backup"))

    def post(passphrase):
        return client.post(
            "/settings/backup/restore",
            data={
                "csrf_token": token, "backup_id": str(backup_id), "lost_acknowledged": "1",
                "reason": "Synthetic wrong-passphrase check", "passphrase": passphrase,
                "current_password": "Backup-Test-Password-123!",
            },
            follow_redirects=False,
        )

    response = post("synthetic-passphrase-bob")
    assert response.status_code == 303
    assert response.headers["location"] == "/settings/backup?error=passphrase_wrong_or_damaged"
    page = client.get(response.headers["location"])
    assert "غير صحيحة أو ملف النسخة تالف" in page.text
    # A passphrase that opens no key at all keeps the plain wrong-passphrase page.
    response = post("synthetic-passphrase-typo")
    assert response.headers["location"] == "/settings/backup?error=passphrase_wrong"


def _failing_restore_setup(client, tmp_path, monkeypatch, *, rollback_fails):
    """A restore that fails after the pre-restore backup exists; returns (backup_id, pre_restore_archive)."""
    from datetime import datetime, timezone

    from app import backup_workflow
    from app.backup_crypto import encrypt_file
    from app.backup_workflow import sha256_file
    from app.models import SystemSetting

    factory = client.test_session_factory
    backup_root = tmp_path / "drive-backups"
    backup_root.mkdir()
    from app.backup_crypto import load_data_key

    plain = _fabricate_backup_archive(tmp_path / "plain.zip", "manual", datetime(2026, 11, 7, tzinfo=timezone.utc))
    archive = backup_root / "manual" / "archived.zip.enc"
    archive.parent.mkdir(parents=True, exist_ok=True)
    with factory.begin() as db:
        set_passphrase(db, "synthetic-passphrase-alice", actor="backup-admin")
        encrypt_file(load_data_key(db), plain, archive)
        db.add(SystemSetting(key="backup_root", value=str(backup_root), updated_by="backup-admin"))
        run = BackupRun(
            backup_type="manual", status="success", archive_path=str(archive),
            sha256=sha256_file(archive), size_bytes=archive.stat().st_size,
            created_at=datetime(2026, 11, 7, tzinfo=timezone.utc), initiated_by="backup-admin",
        )
        db.add(run)
        db.flush()
        backup_id = run.id
    snap = _fabricate_backup_archive(
        backup_root / "pre_restore" / "snap.zip", "pre_restore", datetime(2026, 11, 8, tzinfo=timezone.utc)
    )

    def fake_create_backup(db, backup_type, actor):
        run = BackupRun(
            backup_type=backup_type, status="success", archive_path=str(snap), sha256=sha256_file(snap),
            size_bytes=snap.stat().st_size, created_at=datetime(2026, 11, 8, tzinfo=timezone.utc), initiated_by=actor,
        )
        db.add(run)
        db.flush()
        return run

    calls = []

    def failing_restore(path, root, expected_sha256=None, data_key=None, **kwargs):
        calls.append(path)
        if len(calls) == 1 or rollback_fails:
            raise RuntimeError("synthetic swap failure")

    monkeypatch.setattr("app.db.SessionLocal", factory)
    monkeypatch.setattr(backup_workflow, "create_backup", fake_create_backup)
    monkeypatch.setattr(backup_workflow, "_restore_archive_contents", failing_restore)
    return backup_id, snap


def _post_restore(client, backup_id):
    token = csrf(client.get("/settings/backup"))
    return client.post(
        "/settings/backup/restore",
        data={
            "csrf_token": token, "backup_id": str(backup_id), "lost_acknowledged": "1",
            "reason": "Synthetic failing restore", "passphrase": "synthetic-passphrase-alice",
            "current_password": "Backup-Test-Password-123!",
        },
        follow_redirects=False,
    )


@pytest.mark.parametrize("rollback_fails", [False, True])
def test_failed_restore_screen_shows_the_preserved_pre_restore_path(backup_client, tmp_path, monkeypatch, rollback_fails):
    backup_id, snap = _failing_restore_setup(backup_client, tmp_path, monkeypatch, rollback_fails=rollback_fails)
    login(backup_client)
    response = _post_restore(backup_client, backup_id)
    assert response.headers["location"] == "/settings/backup?error=restore"
    page = backup_client.get(response.headers["location"])
    assert str(snap.resolve()) in page.text
    assert "نسخة ما قبل الاستعادة محفوظة" in page.text


def test_restore_failure_note_is_not_shown_for_other_errors_or_stale(backup_client, tmp_path, monkeypatch):
    backup_id, snap = _failing_restore_setup(backup_client, tmp_path, monkeypatch, rollback_fails=False)
    login(backup_client)
    _post_restore(backup_client, backup_id)
    # Other error pages never show it.
    assert "نسخة ما قبل الاستعادة محفوظة" not in backup_client.get("/settings/backup?error=path").text
    assert "نسخة ما قبل الاستعادة محفوظة" not in backup_client.get("/settings/backup").text
    # A later restore that fails before any pre-restore backup clears the old note.
    response = backup_client.post(
        "/settings/backup/restore",
        data={
            "csrf_token": csrf(backup_client.get("/settings/backup")), "backup_id": str(backup_id),
            "lost_acknowledged": "1", "reason": "second attempt", "passphrase": "synthetic-passphrase-typo",
            "current_password": "Backup-Test-Password-123!",
        },
        follow_redirects=False,
    )
    assert response.headers["location"] == "/settings/backup?error=passphrase_wrong"
    from app.backup_workflow import LAST_RESTORE_FAILURE_FILE, get_backup_root

    with backup_client.test_session_factory() as db:
        assert not (get_backup_root(db) / LAST_RESTORE_FAILURE_FILE).exists()


def test_restore_failure_note_outside_backup_folder_is_ignored(tmp_path):
    import json as jsonlib

    from app.backup_workflow import LAST_RESTORE_FAILURE_FILE, read_restore_failure_note

    root = tmp_path / "drive"
    root.mkdir()
    outside = tmp_path / "elsewhere.zip.enc"
    outside.write_bytes(b"x")
    (root / LAST_RESTORE_FAILURE_FILE).write_text(
        jsonlib.dumps({"pre_restore_archive": str(outside), "rolled_back": True}), encoding="utf-8")
    assert read_restore_failure_note(root) is None
    inside = root / "pre_restore" / "snap.zip.enc"
    inside.parent.mkdir()
    inside.write_bytes(b"x")
    (root / LAST_RESTORE_FAILURE_FILE).write_text(
        jsonlib.dumps({"pre_restore_archive": str(inside), "rolled_back": False}), encoding="utf-8")
    assert read_restore_failure_note(root) == {"pre_restore_archive": str(inside.resolve()), "rolled_back": False}
    assert read_restore_failure_note(None) is None


def test_the_restore_warning_separates_a_normal_restore_from_a_new_device():
    """Decision 14: a normal restore keeps the current password; only a new device needs the backup's admin."""
    from pathlib import Path
    page = (Path('app') / 'templates' / 'backup.html').read_text(encoding='utf-8')
    assert 'بعد الاستعادة العادية سجّل الدخول بكلمة مرورك الحالية.' in page
    assert 'عند الاستعادة على جهاز جديد سجّل الدخول ببيانات مدير النظام المحفوظة في النسخة.' in page
    assert 'بعد نجاحها ستحتاج إلى تسجيل الدخول مرة أخرى باستخدام بيانات المسؤول الموجودة في النسخة المستعادة.' not in page


def test_the_export_page_says_when_the_archive_was_made_with_an_older_key(backup_client, tmp_path, monkeypatch):
    """The folder still leaves the machine, and the page says the key inside is older (8 Dec 2026).

    Refusing this export took away the only copy that survives a lost machine; the preserved key records travel with
    the archive, and the restore path tries them, so the clerk needs to know which passphrase the archive wants.
    """
    import os
    from datetime import datetime, timezone

    from app import backup_workflow
    from app.backup_crypto import encrypt_file

    root = tmp_path / "backups"
    root.mkdir()
    monkeypatch.setattr(backup_workflow, "default_backup_root", lambda: root)
    client = backup_client
    login(client)
    with client.test_session_factory() as db:
        from app.models import SystemSetting

        db.add(SystemSetting(key=backup_workflow.BACKUP_SETTING_KEY, value=str(root), updated_by="test"))
        set_passphrase(db, "synthetic-backup-passphrase", actor="test")
        db.commit()
        backup_workflow.export_key_file(db)
        db.commit()

    other_key = bytes.fromhex(os.urandom(32).hex())
    plain = tmp_path / "payload.zip"
    plain.write_bytes(b"an archive from a previous installation")
    archive = root / "older_backup.zip.enc"
    encrypt_file(other_key, plain, archive)
    with client.test_session_factory() as db:
        run = BackupRun(backup_type="manual", status="success", archive_path=str(archive), sha256="b" * 64,
                        size_bytes=archive.stat().st_size, created_at=datetime.now(timezone.utc),
                        verified_at=datetime.now(timezone.utc), initiated_by="test")
        db.add(run)
        db.commit()
        run_id = run.id

    destination = tmp_path / "flash"
    destination.mkdir()
    token = csrf(client.get("/settings/backup"))
    response = client.post(
        "/settings/backup/export",
        data={"csrf_token": token, "backup_id": str(run_id), "destination": str(destination)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    location = response.headers["location"]
    assert "success=export" in location and "older_key=1" in location
    page = client.get(location).text
    assert "هذه النسخة اتعملت بمفتاح تشفير أقدم" in page


def test_each_restore_refusal_reason_reaches_the_screen_in_its_own_sentence(backup_client):
    """A restore that fails for one of the four named reasons must say which one, and what to do about it.

    The route used to answer `?error=restore` for all of them, so the page said "the restore failed, check the log" and
    the sentence with the next step never reached the screen (Main, 11 Dec 2026)."""
    from app.backup_workflow import DAMAGED_ARCHIVE_MESSAGE
    from app.restore_refusal import RESTORE_REFUSAL_CODES, restore_refusal_code

    expected = {
        'restore_damaged': DAMAGED_ARCHIVE_MESSAGE,
        'restore_digest': 'The backup archive hash does not match its saved record.',
        'restore_missing': 'The selected backup file does not exist.',
        'restore_version': 'Unsupported backup format version.',
    }
    for code, message in expected.items():
        assert restore_refusal_code(ValueError(message)) == code, message
    assert restore_refusal_code(FileNotFoundError('The selected backup file does not exist.')) == 'restore_missing'
    # A reason outside the four keeps the general sentence rather than being guessed into one of them.
    assert restore_refusal_code(ValueError('something else entirely')) is None
    assert set(expected) == set(RESTORE_REFUSAL_CODES.values())

    client = backup_client
    login(client)
    generic = 'تعذرت الاستعادة'
    for code, sentence in {
        'restore_damaged': 'النسخة المحددة تالفة ومش بتفتح',
        'restore_digest': 'بصمة النسخة المحددة مش مطابقة',
        'restore_missing': 'ملف النسخة المحددة مش موجود',
        'restore_version': 'بصيغة مش من صيغ النسخة الحالية',
    }.items():
        page = client.get(f"/settings/backup?error={code}")
        assert page.status_code == 200, code
        assert sentence in page.text, code
        assert generic not in page.text, (code, 'the general restore sentence answered instead of its own')


def test_the_restore_route_answers_the_damaged_archive_with_its_own_code(backup_client, monkeypatch):
    from app.backup_workflow import DAMAGED_ARCHIVE_MESSAGE

    client = backup_client
    login(client)
    token = csrf(client.get("/settings/backup"))
    with client.test_session_factory() as db:
        db.add(BackupRun(backup_type="manual", status="success", archive_path="/tmp/synthetic-damaged.zip",
                         sha256="0" * 64, initiated_by="backup-admin"))
        db.commit()
        backup_id = db.scalar(select(BackupRun.id))
        set_passphrase(db, "Synthetic-Restore-Passphrase-1", actor="backup-admin")
        db.commit()

    def refuse(*args, **kwargs):
        raise ValueError(DAMAGED_ARCHIVE_MESSAGE)

    monkeypatch.setattr("app.main.restore_backup", refuse)
    response = client.post(
        "/settings/backup/restore",
        data={
            "csrf_token": token,
            "backup_id": str(backup_id),
            "lost_acknowledged": "1",
            "reason": "Synthetic damaged archive",
            "current_password": "Backup-Test-Password-123!",
            "passphrase": "Synthetic-Restore-Passphrase-1",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].endswith("error=restore_damaged"), response.headers["location"]

"""Backup encryption: passphrase wrapping, chunked AES-GCM, restore integration."""
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import backup_crypto
from app.backup_crypto import (
    PassphraseRequiredError,
    WrongPassphraseError,
    decrypt_file,
    encrypt_file,
    has_passphrase,
    is_encrypted_archive,
    load_data_key,
    set_passphrase,
    unwrap_data_key_for_restore,
    verify_passphrase,
)
from app.backup_workflow import verify_backup_archive
from app.db import Base

PASSPHRASE = "correct horse battery staple 123"


@pytest.fixture()
def db_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_set_and_verify_passphrase(db_factory):
    with db_factory.begin() as db:
        assert not has_passphrase(db)
        set_passphrase(db, PASSPHRASE, "admin")
        assert has_passphrase(db)
        assert verify_passphrase(db, PASSPHRASE)
        assert not verify_passphrase(db, "wrong passphrase")
        assert load_data_key(db) is not None
        with pytest.raises(WrongPassphraseError):
            unwrap_data_key_for_restore(db, "wrong passphrase")


def test_passphrase_too_short_and_change_rules(db_factory):
    with db_factory.begin() as db:
        with pytest.raises(ValueError, match="passphrase_too_short"):
            set_passphrase(db, "short", "admin")
        set_passphrase(db, PASSPHRASE, "admin")
        with pytest.raises(ValueError, match="current_passphrase_required"):
            set_passphrase(db, "a brand new passphrase", "admin")
        with pytest.raises(WrongPassphraseError):
            set_passphrase(db, "a brand new passphrase", "admin", current_passphrase="wrong one")


def test_change_passphrase_keeps_backups_readable(db_factory, tmp_path):
    with db_factory.begin() as db:
        set_passphrase(db, PASSPHRASE, "admin")
        key_before = load_data_key(db)
        payload = tmp_path / "plain.bin"
        payload.write_bytes(b"synthetic backup bytes" * 100)
        enc = tmp_path / "archive.zip.enc"
        encrypt_file(key_before, payload, enc)
        set_passphrase(db, "new passphrase 456", "admin", current_passphrase=PASSPHRASE)
        assert not verify_passphrase(db, PASSPHRASE)
        unwrapped = unwrap_data_key_for_restore(db, "new passphrase 456")
        assert unwrapped == key_before
        out = tmp_path / "out.bin"
        decrypt_file(unwrapped, enc, out)
        assert out.read_bytes() == payload.read_bytes()


def test_chunked_roundtrip_and_tamper_detection(db_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_crypto, "CHUNK_SIZE", 1024)
    with db_factory.begin() as db:
        set_passphrase(db, PASSPHRASE, "admin")
        key = load_data_key(db)
    payload = tmp_path / "big.bin"
    payload.write_bytes(bytes(range(256)) * 40)  # ~10 KB across many 1 KB chunks
    enc = tmp_path / "big.zip.enc"
    encrypt_file(key, payload, enc)
    assert is_encrypted_archive(enc)
    assert not is_encrypted_archive(payload)
    out = tmp_path / "big.out"
    decrypt_file(key, enc, out)
    assert out.read_bytes() == payload.read_bytes()
    # Wrong key fails.
    with pytest.raises(ValueError):
        decrypt_file(b"\x01" * 32, enc, tmp_path / "wrong.out")
    # Truncation fails (end marker missing).
    truncated = tmp_path / "truncated.enc"
    truncated.write_bytes(enc.read_bytes()[:-8])
    with pytest.raises(ValueError):
        decrypt_file(key, truncated, tmp_path / "trunc.out")
    # Dropped middle chunk fails integrity.
    data = bytearray(enc.read_bytes())
    header = 8 + 8 + 4
    block = 1024 + 16
    del data[header + block:header + 2 * block]
    damaged = tmp_path / "damaged.enc"
    damaged.write_bytes(bytes(data))
    with pytest.raises(ValueError):
        decrypt_file(key, damaged, tmp_path / "damaged.out")


def test_key_file_enables_disaster_recovery_without_database(db_factory, tmp_path):
    from app.backup_crypto import export_public_record, unwrap_data_key_from_record
    from app.backup_workflow import KEY_FILE_NAME, export_key_file
    from app.models import SystemSetting

    with db_factory.begin() as db:
        db.add(SystemSetting(key="backup_root", value=str(tmp_path), updated_by="admin"))
        set_passphrase(db, PASSPHRASE, "admin")
        expected_key = load_data_key(db)
        key_path = export_key_file(db)
    assert key_path == tmp_path / KEY_FILE_NAME
    payload = json.loads(key_path.read_text(encoding="utf-8"))
    assert "data_key" not in payload  # the key file never carries the plaintext key
    assert payload["wrapped_key"] and payload["kdf_salt"]
    # Fresh-install recovery: unwrap straight from the exported record.
    assert unwrap_data_key_from_record(payload, PASSPHRASE) == expected_key
    with pytest.raises(WrongPassphraseError):
        unwrap_data_key_from_record(payload, "wrong passphrase")


def _make_plain_zip(path: Path, backup_type: str = "daily", created: datetime | None = None) -> Path:
    created = created or datetime(2026, 11, 20, tzinfo=timezone.utc)
    dump = b"synthetic PostgreSQL custom-format dump bytes"
    manifest = {
        "format_version": 1,
        "application": "M.Y. Business Hotel HR & Payroll System",
        "backup_type": backup_type,
        "created_at": created.isoformat(),
        "database_sha256": hashlib.sha256(dump).hexdigest(),
        "employee_photos_sha256": hashlib.sha256(b"").hexdigest(),
        "employee_photo_count": 0,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("database.dump", dump)
        archive.writestr("manifest.json", json.dumps(manifest))
    return path


def test_verify_encrypted_archive_needs_data_key(db_factory, tmp_path):
    with db_factory.begin() as db:
        set_passphrase(db, PASSPHRASE, "admin")
        key = load_data_key(db)
    plain = _make_plain_zip(tmp_path / "daily" / "valid.zip")
    enc = tmp_path / "daily" / "valid.zip.enc"
    encrypt_file(key, plain, enc)
    plain.unlink()
    with pytest.raises(PassphraseRequiredError):
        verify_backup_archive(enc)
    manifest = verify_backup_archive(enc, data_key=key)
    assert manifest["backup_type"] == "daily"


def test_damaged_record_fails_closed(db_factory, tmp_path, monkeypatch):
    """A damaged encryption record must never silently yield plaintext archives."""
    from app import backup_workflow
    from app.backup_crypto import SETTING_KEY, EncryptionRecordError
    from app.models import SystemSetting

    with db_factory.begin() as db:
        set_passphrase(db, PASSPHRASE, "admin")
        record = db.get(SystemSetting, SETTING_KEY)
        assert has_passphrase(db)

        record.value = "{not-json"
        db.flush()
        assert has_passphrase(db)  # presence, not parseability
        with pytest.raises(EncryptionRecordError):
            load_data_key(db)

        record.value = json.dumps({"version": 2})
        db.flush()
        with pytest.raises(EncryptionRecordError):
            load_data_key(db)

        record.value = json.dumps({"version": 1, "data_key": "not-hex"})
        db.flush()
        with pytest.raises(EncryptionRecordError):
            load_data_key(db)

        # create_backup fails closed: failed run recorded, no archive written.
        root = tmp_path / "backups"
        root.mkdir()
        db.add(SystemSetting(key=backup_workflow.BACKUP_SETTING_KEY, value=str(root), updated_by="synthetic-admin"))
        db.flush()
        monkeypatch.setattr(
            backup_workflow,
            "validate_backup_root",
            lambda path_value, require_external=True: Path(path_value),
        )
        run = backup_workflow.create_backup(db, "manual", "synthetic-admin")
        assert run.status == "failed"
        assert "damaged" in run.error_message
        assert list(root.iterdir()) == []

        # verify_passphrase fails closed on the damaged record too.
        with pytest.raises(ValueError):
            verify_passphrase(db, PASSPHRASE)


def test_restore_cli_rejects_missing_archive(tmp_path):
    from app.restore_cli import main

    assert main(["--archive", str(tmp_path / "missing.zip.enc")]) == 2


def test_restore_cli_language_selection(tmp_path, capsys, monkeypatch):
    from app.restore_cli import main

    missing = tmp_path / "missing.zip.enc"
    assert main(["--archive", str(missing)]) == 2
    assert "النسخة غير موجودة" in capsys.readouterr().out  # Arabic default
    assert main(["--archive", str(missing), "--lang", "zh"]) == 2
    assert "找不到备份文件" in capsys.readouterr().out
    monkeypatch.setenv("MYHOTEL_LANG", "en")
    assert main(["--archive", str(missing)]) == 2
    assert "Archive not found" in capsys.readouterr().out
    monkeypatch.setenv("MYHOTEL_LANG", "fr")
    assert main(["--archive", str(missing)]) == 2
    assert "Unsupported language" in capsys.readouterr().out


def test_restore_cli_requires_configured_passphrase(tmp_path, capsys, monkeypatch):
    from app import restore_cli
    archive = tmp_path / "manual" / "backup.zip"
    archive.parent.mkdir(parents=True)
    archive.write_bytes(b"synthetic archive bytes")
    monkeypatch.setattr(restore_cli, "_apply_migrations", lambda: None)

    class _NoPassphraseSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(restore_cli, "has_passphrase", lambda db: False)
    monkeypatch.setattr(restore_cli, "SessionLocal", lambda: _NoPassphraseSession())
    assert restore_cli.main(["--archive", str(archive)]) == 2
    assert "مشفّرة إجباريًا" in capsys.readouterr().out
    assert restore_cli.main(["--archive", str(archive), "--lang", "en"]) == 2
    assert "must be encrypted" in capsys.readouterr().out


def test_encrypted_archive_accepts_key_probe(tmp_path):
    import os

    from app.backup_crypto import CHUNK_SIZE, encrypted_archive_accepts_key

    key_a = b"a" * 32
    key_b = b"b" * 32

    small = tmp_path / "small.bin"
    small.write_bytes(os.urandom(2000))  # below one chunk: short-segment path
    small_enc = tmp_path / "small.zip.enc"
    encrypt_file(key_a, small, small_enc)
    assert encrypted_archive_accepts_key(key_a, small_enc)
    assert not encrypted_archive_accepts_key(key_b, small_enc)

    big = tmp_path / "big.bin"
    big.write_bytes(os.urandom(CHUNK_SIZE + 100))  # full first chunk path
    big_enc = tmp_path / "big.zip.enc"
    encrypt_file(key_a, big, big_enc)
    assert encrypted_archive_accepts_key(key_a, big_enc)
    assert not encrypted_archive_accepts_key(key_b, big_enc)

    assert not encrypted_archive_accepts_key(key_a, tmp_path / "missing.enc")


def test_setting_a_passphrase_refuses_a_damaged_record_instead_of_replacing_it(db_factory):
    """A damaged record used to read as None, so this path generated a new data key without asking for the old
    passphrase and orphaned every archive the damaged record still opens (reviewer3 M9 on 438ce82)."""
    from app.models import SystemSetting

    with db_factory.begin() as db:
        db.add(SystemSetting(key="backup_encryption", value="{not json", updated_by="synthetic-admin"))
        db.flush()
    with db_factory.begin() as db:
        with pytest.raises(backup_crypto.EncryptionRecordError):
            set_passphrase(db, PASSPHRASE, "admin")
    with db_factory() as db:
        assert db.get(SystemSetting, "backup_encryption").value == "{not json"   # the record was not replaced


@pytest.mark.parametrize("size", [
    pytest.param(0, id="empty"),
    pytest.param(1024 - 17, id="one-short-of-the-window"),
    pytest.param(1024 - 16, id="window-start"),
    pytest.param(1024 - 9, id="window-middle"),
    pytest.param(1024 - 1, id="window-end"),
    pytest.param(1024, id="exactly-one-chunk"),
    pytest.param(1024 + 1, id="one-byte-past-a-chunk"),
    pytest.param(2 * 1024 - 16, id="window-on-a-second-chunk"),
    pytest.param(2 * 1024 + 5, id="past-two-chunks"),
])
def test_every_final_chunk_length_round_trips(tmp_path, monkeypatch, size):
    """BK-1, 9 Dec 2026: a final chunk 16 bytes short of full swallowed the end marker and failed at restore.

    The reader used to guess the last segment from a fixed read of chunk_size + 16, so 16 lengths out of every chunk
    failed the integrity check - about one backup in 262,000 - and only when someone tried to restore it. The layout
    comes from the archive's own length now, so every final chunk length has to round trip.
    """
    monkeypatch.setattr(backup_crypto, "CHUNK_SIZE", 1024)
    key = hashlib.sha256(b"bk1-boundary").digest()
    source = tmp_path / "plain.bin"
    source.write_bytes(bytes(range(256)) * (size // 256) + bytes(size % 256))
    encrypted = tmp_path / "archive.enc"
    encrypt_file(key, source, encrypted)
    restored = tmp_path / "restored.bin"
    decrypt_file(key, encrypted, restored)
    assert restored.read_bytes() == source.read_bytes()
    assert backup_crypto.encrypted_archive_accepts_key(key, encrypted) is True
    # The fix must not loosen the integrity check: a wrong key is still refused at both gates.
    assert backup_crypto.encrypted_archive_accepts_key(b"\x02" * 32, encrypted) is False
    with pytest.raises(ValueError):
        decrypt_file(b"\x02" * 32, encrypted, tmp_path / "wrong.bin")


def test_the_real_four_megabyte_boundary_round_trips(tmp_path):
    """The length the review measured: 4 MiB - 16 bytes failed to decrypt on the real CHUNK_SIZE."""
    key = hashlib.sha256(b"bk1-real").digest()
    source = tmp_path / "plain.bin"
    source.write_bytes(b"m" * (backup_crypto.CHUNK_SIZE - 16))
    encrypted = tmp_path / "archive.enc"
    encrypt_file(key, source, encrypted)
    restored = tmp_path / "restored.bin"
    decrypt_file(key, encrypted, restored)
    assert restored.read_bytes() == source.read_bytes()
    assert backup_crypto.encrypted_archive_accepts_key(key, encrypted) is True

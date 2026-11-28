"""Backup, verify and restore of var/legacy_leave_evidence (original legacy leave workbooks).

Part 1 needs no database. Part 2 is a real create, encrypt, verify and restore round trip on a
disposable PostgreSQL database named synthetic_archive_*, gated like the other archive tests
(MANUAL_ARCHIVE_ROUNDTRIP=1). Synthetic bytes only.
"""
import hashlib
import json
import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.backup_workflow import verify_backup_archive

APP = "M.Y. Business Hotel HR & Payroll System"
DUMP = b"synthetic dump"
XLSX_A = b"synthetic legacy workbook A"
XLSX_B = b"synthetic legacy workbook B"


def _name(data):
    return hashlib.sha256(data).hexdigest() + ".xlsx"


def _tree_hash(items):
    digest = hashlib.sha256()
    for name, data in sorted(items):
        digest.update(name.encode())
        digest.update(hashlib.sha256(data).hexdigest().encode("ascii"))
    return digest.hexdigest()


def _build(path, *, files=((_name(XLSX_A), XLSX_A),), declare=True, patch=None, extra=()):
    manifest = {
        "format_version": 1,
        "application": APP,
        "backup_type": "manual",
        "created_at": datetime(2026, 11, 28, tzinfo=timezone.utc).isoformat(),
        "database_sha256": hashlib.sha256(DUMP).hexdigest(),
        "employee_photos_sha256": hashlib.sha256().hexdigest(),
        "employee_photo_count": 0,
    }
    if declare:
        manifest["legacy_leave_evidence_sha256"] = _tree_hash(files)
        manifest["legacy_leave_evidence_count"] = len(files)
    manifest.update(patch or {})
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("database.dump", DUMP)
        for name, data in files:
            zf.writestr("legacy_leave_evidence/" + name, data)
        for name, data in extra:
            zf.writestr(name, data)
        zf.writestr("manifest.json", json.dumps(manifest))
    return path


def test_declared_legacy_evidence_verifies(tmp_path):
    manifest = verify_backup_archive(_build(tmp_path / "ok.zip"))
    assert manifest["legacy_leave_evidence_count"] == 1


def test_old_archive_without_legacy_fields_still_verifies(tmp_path):
    assert verify_backup_archive(_build(tmp_path / "old.zip", files=(), declare=False))


@pytest.mark.parametrize("kwargs,match", [
    (dict(declare=False), "undeclared legacy"),
    (dict(patch={"legacy_leave_evidence_sha256": "0" * 64}), "does not match the manifest"),
    (dict(patch={"legacy_leave_evidence_count": 2}), "does not match the manifest"),
    (dict(patch={"legacy_leave_evidence_count": True}), "legacy evidence count"),
    (dict(patch={"legacy_leave_evidence_sha256": "xyz"}), "SHA-256"),
    (dict(extra=[("legacy_leave_evidence/notes.txt", b"x")]), "unexpected file"),
    (dict(extra=[("legacy_leave_evidence/sub/" + _name(XLSX_B), XLSX_B)]), "unexpected file"),
    (dict(extra=[("legacy_leave_evidence/../escape.xlsx", b"x")]), "unsafe"),
])
def test_bad_legacy_evidence_is_refused(tmp_path, kwargs, match):
    with pytest.raises(ValueError, match=match):
        verify_backup_archive(_build(tmp_path / "bad.zip", **kwargs))


def test_name_must_match_content_even_when_manifest_agrees(tmp_path):
    """A valid-looking name carrying other bytes could shadow a real original on restore."""
    wrong_name = _name(XLSX_B)  # digest of B, content is A
    files = ((wrong_name, XLSX_A),)
    with pytest.raises(ValueError, match="name does not match its content"):
        verify_backup_archive(_build(tmp_path / "shadow.zip", files=files))


@pytest.mark.parametrize("entry", ["legacy_leave_evidence/", "legacy_leave_evidence/sub/"])
def test_directory_entries_under_legacy_folder_are_refused(tmp_path, entry):
    with pytest.raises(ValueError, match="unexpected file"):
        verify_backup_archive(_build(tmp_path / "dir.zip", extra=[(entry, b"")]))


def test_tampered_legacy_file_is_refused(tmp_path):
    name = _name(XLSX_A)
    path = _build(tmp_path / "t.zip")
    # same declared hash, different bytes inside the archive
    tampered = tmp_path / "t2.zip"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tampered, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "legacy_leave_evidence/" + name:
                data = b"tampered"
            dst.writestr(info.filename, data)
    with pytest.raises(ValueError, match="does not match"):
        verify_backup_archive(tampered)


@pytest.mark.skipif(os.environ.get("MANUAL_ARCHIVE_ROUNDTRIP") != "1",
                    reason="Disposable synthetic_archive_* database and matching pg client tools required")
def test_real_roundtrip_includes_legacy_evidence_and_restore_only_adds(tmp_path, monkeypatch):
    from app import backup_workflow as b
    from app.backup_crypto import load_data_key, set_passphrase
    from app.db import SessionLocal, engine
    from app.models import SystemSetting

    assert engine.url.database.startswith("synthetic_archive_")
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    photos, legacy = tmp_path / "photos", tmp_path / "legacy"
    photos.mkdir()
    legacy.mkdir()
    monkeypatch.setattr(b, "PHOTO_DIRECTORY", photos)
    monkeypatch.setattr(b, "LEGACY_EVIDENCE_DIRECTORY", legacy)
    original = b.validate_backup_root
    monkeypatch.setattr(b, "validate_backup_root",
                        lambda value, require_external=True: original(value, require_external=False))
    phrase = "synthetic-only-legacy-evidence-roundtrip"
    with SessionLocal.begin() as db:
        db.add(SystemSetting(key="backup_root", value=str(backup_root), updated_by="synthetic"))
        set_passphrase(db, phrase, "synthetic")
    (legacy / _name(XLSX_A)).write_bytes(XLSX_A)
    with SessionLocal.begin() as db:
        saved = b.create_backup(db, "manual", "synthetic")
        assert saved.status == "success", saved.error_message
        archive, archive_sha = Path(saved.archive_path), saved.sha256
        manifest = b.verify_backup_archive(archive, archive_sha, load_data_key(db))
    assert archive.suffix == ".enc"
    assert manifest["legacy_leave_evidence_count"] == 1
    assert manifest["legacy_leave_evidence_sha256"] == _tree_hash([(_name(XLSX_A), XLSX_A)])
    # After the backup: the original is lost, and a newer workbook was uploaded.
    (legacy / _name(XLSX_A)).unlink()
    (legacy / _name(XLSX_B)).write_bytes(XLSX_B)
    b.restore_backup(archive, archive_sha, actor="synthetic", reason="Synthetic legacy evidence roundtrip",
                     passphrase=phrase)
    assert (legacy / _name(XLSX_A)).read_bytes() == XLSX_A   # restored from the archive
    assert (legacy / _name(XLSX_B)).read_bytes() == XLSX_B   # newer file never deleted

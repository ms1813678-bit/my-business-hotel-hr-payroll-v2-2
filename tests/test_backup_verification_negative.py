"""Negative checks for backup archive verification (item 5 hardening).

Every case builds a small synthetic archive, damages exactly one thing and expects a refusal
before any restore could start. No real data, no database needed.
"""
import hashlib
import os
import json
import secrets
import stat
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.backup_crypto import encrypt_file
from app.backup_workflow import PassphraseRequiredError, verify_backup_archive

APP = "M.Y. Business Hotel HR & Payroll System"
DUMP = b"synthetic dump bytes"
PHOTO = b"synthetic photo bytes"


def _photo_hash(name="a.jpg", data=PHOTO):
    d = hashlib.sha256()
    d.update(name.encode())
    d.update(hashlib.sha256(data).hexdigest().encode("ascii"))
    return d.hexdigest()


def _build(path: Path, *, manifest_patch=None, dump=DUMP, extra=None, drop=()):
    manifest = {
        "format_version": 1,
        "application": APP,
        "backup_type": "manual",
        "created_at": datetime(2026, 11, 7, tzinfo=UTC).isoformat(),
        "database_sha256": hashlib.sha256(DUMP).hexdigest(),
        "employee_photos_sha256": _photo_hash(),
        "employee_photo_count": 1,
    }
    manifest.update(manifest_patch or {})
    with zipfile.ZipFile(path, "w") as zf:
        if "database.dump" not in drop:
            zf.writestr("database.dump", dump)
        zf.writestr("employee_photos/a.jpg", PHOTO)
        if "manifest.json" not in drop:
            zf.writestr("manifest.json", json.dumps(manifest))
        for info, data in (extra or []):
            # Windows zipfile turns "\\" into "/" when it builds the entry; set the name afterwards
            # so a backslash entry reaches the verifier on every platform.
            entry = zipfile.ZipInfo("placeholder")
            entry.filename = info
            zf.writestr(entry, data)
    return path


def test_baseline_valid(tmp_path):
    assert verify_backup_archive(_build(tmp_path / "ok.zip"))["backup_type"] == "manual"


@pytest.mark.parametrize("kwargs,match", [
    ({"dump": b"tampered dump"}, "Database dump hash"),
    ({"manifest_patch": {"employee_photos_sha256": "0" * 64}}, "photo archive hash"),
    ({"manifest_patch": {"employee_photo_count": 2}}, "photo count"),
    ({"manifest_patch": {"employee_photo_count": True}}, "photo count"),
    ({"manifest_patch": {"employee_photo_count": -1}}, "photo count"),
    ({"manifest_patch": {"format_version": 2}}, "Unsupported backup format"),
    ({"manifest_patch": {"backup_type": "hourly"}}, "invalid backup type"),
    ({"manifest_patch": {"created_at": "not-a-date"}}, "creation timestamp"),
    ({"manifest_patch": {"database_sha256": "XYZ"}}, "SHA-256"),
    ({"manifest_patch": {"database_sha256": "G" * 64}}, "SHA-256"),
    ({"drop": ("manifest.json",)}, "exactly one manifest"),
    ({"drop": ("database.dump",)}, "exactly one manifest"),
    ({"extra": [("notes.txt", b"x")]}, "unexpected file"),
    pytest.param(
        {"extra": [("employee_photos\\evil.jpg", b"x")]}, "unsafe",
        marks=pytest.mark.skipif(
            os.sep == "\\",
            reason="zipfile on Windows reads a backslash in an entry name back as '/', so that entry cannot exist there; "
                   "the '..' cases below cover unsafe names on Windows",
        ),
    ),
    ({"extra": [("employee_photos/../evil.jpg", b"x")]}, "unsafe"),
    ({"extra": [("../evil.txt", b"x")]}, "unsafe"),
    ({"extra": [("/abs.txt", b"x")]}, "unsafe"),
    ({"extra": [("C:/evil.txt", b"x")]}, "unsafe"),
    ({"extra": [("database.dump", b"dup")]}, "duplicate"),
])
def test_damaged_archive_is_refused(tmp_path, kwargs, match):
    archive = _build(tmp_path / "bad.zip", **kwargs)
    with pytest.raises((ValueError, KeyError), match=match):
        verify_backup_archive(archive)


def test_symlink_member_is_refused(tmp_path):
    path = _build(tmp_path / "ln.zip")
    with zipfile.ZipFile(path, "a") as zf:
        info = zipfile.ZipInfo("employee_photos/link.jpg")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "database.dump")
    with pytest.raises(ValueError, match="symbolic"):
        verify_backup_archive(path)


def test_non_zip_and_empty_files_are_refused(tmp_path):
    junk = tmp_path / "junk.zip"
    junk.write_bytes(b"this is not a zip")
    with pytest.raises((ValueError, zipfile.BadZipFile)):
        verify_backup_archive(junk)
    empty = tmp_path / "empty.zip"
    empty.write_bytes(b"")
    with pytest.raises((ValueError, zipfile.BadZipFile)):
        verify_backup_archive(empty)
    with pytest.raises(FileNotFoundError):
        verify_backup_archive(tmp_path / "missing.zip")


def test_expected_archive_hash_mismatch_is_refused(tmp_path):
    with pytest.raises(ValueError, match="hash"):
        verify_backup_archive(_build(tmp_path / "h.zip"), "f" * 64)


def test_encrypted_archive_needs_key_and_refuses_wrong_key_and_bit_flip(tmp_path):
    plain = _build(tmp_path / "p.zip")
    key = secrets.token_bytes(32)
    enc = tmp_path / "p.enc"
    encrypt_file(key, plain, enc)
    assert verify_backup_archive(enc, data_key=key)["format_version"] == 1
    with pytest.raises(PassphraseRequiredError):
        verify_backup_archive(enc)
    with pytest.raises(ValueError):
        verify_backup_archive(enc, data_key=secrets.token_bytes(32))
    raw = bytearray(enc.read_bytes())
    raw[len(raw) // 2] ^= 0x01
    flipped = tmp_path / "flip.enc"
    flipped.write_bytes(bytes(raw))
    with pytest.raises(ValueError):
        verify_backup_archive(flipped, data_key=key)
    # An encrypted archive must never be accepted as plaintext by dropping the key requirement.
    assert enc.read_bytes()[:4] != b"PK\x03\x04"

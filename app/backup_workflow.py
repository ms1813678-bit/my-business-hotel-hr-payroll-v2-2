"""Verified local PostgreSQL backups, on the machine's own disk.

Mo, 7 Dec 2026: there is no always-connected external drive. Backups go to a folder on the internal
disk, the page shows the free space and warns when it runs low, and he copies a backup onto a flash drive himself
when he wants one. Nothing is deleted automatically: a cleanup happens only when he confirms it (7 Dec 2026
2:50 PM).
"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.backup_crypto import (
    ENCRYPTED_SUFFIX,
    PassphraseRequiredError,
    WrongPassphraseError,
    WrongPassphraseOrArchiveError,
    decrypt_file,
    encrypt_file,
    encrypted_archive_accepts_key,
    export_public_record,
    has_passphrase,
    is_encrypted_archive,
    load_data_key,
    unwrap_data_key_for_restore,
    unwrap_data_key_from_record,
)
from app.config import settings
from app.models import BackupRun, SystemSetting, utcnow
from app.restore_lock import (
    RESTORE_EPOCH_KEY,
    RESTORE_LOCK_KEY,
    hold_restore_lock,
    open_direct_connection,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PHOTO_DIRECTORY = PROJECT_ROOT / "var" / "employee_photos"
# Original legacy leave workbooks, kept byte-exact by the legacy import screen as <sha256>.xlsx.
# Content-addressed and immutable, so restore only adds missing files and never deletes any.
LEGACY_EVIDENCE_DIRECTORY = PROJECT_ROOT / "var" / "legacy_leave_evidence"
# Written before the public schema is dropped and removed once the restore finishes, so a restore that dies
# halfway is visible at the next start instead of looking like an ordinary empty database (Muse defect 2).
RESTORE_MARKER = PROJECT_ROOT / "var" / "RESTORE_IN_PROGRESS"
LEGACY_EVIDENCE_PREFIX = "legacy_leave_evidence/"
_LEGACY_EVIDENCE_NAME = re.compile(r"[0-9a-f]{64}\.xlsx")
logger = logging.getLogger(__name__)

BACKUP_SETTING_KEY = "backup_root"
KEY_FILE_NAME = "backup_encryption_key.json"

# Mo, 7 Dec 2026: the internal disk is the target, so a fresh install can back up without anyone
# configuring a drive first. The folder sits under the user's local application data on Windows, and under the home
# directory elsewhere, so it survives a reinstall of the program itself.
DEFAULT_BACKUP_FOLDER_NAME = "M.Y. Business Hotel Backups"
IS_WINDOWS = os.name == "nt"
# Free space below this reads as low on the backup page. The page always prints the figure beside the warning, so the
# threshold never hides how much room is actually left; the owner can move the number without touching anything else.
FREE_SPACE_WARNING_BYTES = 5 * 1024 ** 3
PRESERVED_KEY_FILE_PREFIX = "backup_encryption_key.prev-"
LAST_RESTORE_FAILURE_FILE = "last_restore_failure.json"


def _fsync_directory(path: Path) -> None:
    """Best-effort directory fsync so a create/rename survives power loss.

    Unsupported on some filesystems (e.g. Windows directories); durability
    there falls back to the file fsync alone.
    """
    try:
        dir_fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dir_fd)
    except OSError:
        pass
    finally:
        os.close(dir_fd)


def _fsync_file(path: Path) -> None:
    """Flush a finished file's bytes to disk. A failure is an error, never ignored."""
    with open(path, "r+b") as stream:
        os.fsync(stream.fileno())


def _atomic_write_json(path: Path, payload: dict) -> None:
    """Write JSON durably: fsync'd temp file, atomic replace, directory fsync.

    After this returns, the new content survives a power loss on storage that
    honors fsync; an interruption mid-write leaves the old file or the new
    one, never a truncated one.
    """
    temp_path = path.with_name(f".{path.name}.{os.getpid()}-{secrets.token_hex(6)}.tmp")
    with open(temp_path, "w", encoding="utf-8") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, indent=2))
        stream.flush()
        os.fsync(stream.fileno())
    _move_across_volumes(temp_path, path)
    _fsync_directory(path.parent)



def _move_across_volumes(source: Path, target: Path) -> None:
    """Move a file or directory even when the two paths sit on different volumes.

    os.replace and Path.rename are a single directory-entry change, so Windows refuses them across drives with
    WinError 17 ("cannot move the file to a different disk drive"). On a hotel device the archive or the temp
    directory can be on C: while the install lives on D:, and the same refusal would land in the rollback path.
    Copy first, verify the copy, then drop the source, so a failed move leaves the source exactly as it was.
    """
    try:
        os.replace(source, target)
        return
    except OSError as exc:
        if getattr(exc, 'winerror', None) != 17 and exc.errno != errno.EXDEV:
            raise
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
        for item in sorted(source.rglob('*'), reverse=True):
            if item.is_file() and not (target / item.relative_to(source)).is_file():
                raise RuntimeError(f'Copy to the target volume is incomplete: {item}')
        shutil.rmtree(source)
    else:
        shutil.copy2(source, target)
        if source.stat().st_size != target.stat().st_size:
            raise RuntimeError(f'Copy to the target volume is incomplete: {source}')
        source.unlink()


def _read_record_file(record_path: Path, *, attempts: int = 5) -> dict | None:
    """Parse a record slot file, tolerating a briefly partial file from a
    concurrent direct-write claim on filesystems without hard links."""
    for attempt in range(attempts):
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, json.JSONDecodeError):
            record = None
        else:
            return record if isinstance(record, dict) else None
        if attempt + 1 < attempts:
            time.sleep(0.02)
    return None


def _claim_record_slot(record_path: Path, text: str) -> bool:
    """Atomically create the slot with COMPLETE content; False if it exists.

    Primary path: write + fsync a sibling temp file, then hard-link it into
    place, so readers never see a partial slot. Filesystems without hard
    links (e.g. exFAT) fall back to exclusive direct creation, where a
    concurrent reader may briefly see a partial file (readers retry).
    """
    temp_path = record_path.with_name(f".{record_path.name}.{os.getpid()}-{secrets.token_hex(6)}.tmp")
    with open(temp_path, "w", encoding="utf-8") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(temp_path, record_path)
    except FileExistsError:
        linked: bool | None = False
    except OSError:
        linked = None
    else:
        linked = True
    try:
        temp_path.unlink()
    except OSError:
        pass
    if linked is not None:
        if linked:
            _fsync_directory(record_path.parent)
        return linked
    try:
        fd = os.open(record_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    _fsync_directory(record_path.parent)
    return True


def _store_key_record(backup_root: Path, record: dict) -> Path:
    """Content-addressed copy of an exported key record; idempotent.

    Slot claims are atomic creations with complete content, so two writers
    can never replace or tear each other's slot: the loser compares contents
    and either accepts the identical record or lengthens the name. The
    8-char digest prefix is only a name shortener: a collision with a
    DIFFERENT record lengthens the name (16, then the full digest) instead
    of dropping the record. A crashed writer can leave a torn slot behind;
    readers skip unparseable files and a later export re-stores the record
    under a longer name, so no completed export's record is ever lost.
    """
    wrapped = record["wrapped_key"]
    digest = hashlib.sha256(wrapped.encode("utf-8")).hexdigest()
    text = json.dumps(record, ensure_ascii=False, indent=2)
    for length in (8, 16, 64):
        record_path = backup_root / f"{PRESERVED_KEY_FILE_PREFIX}{digest[:length]}.json"
        if _claim_record_slot(record_path, text):
            return record_path
        existing = _read_record_file(record_path)
        if existing is not None and existing.get("wrapped_key") == wrapped:
            return record_path
        if length < 64:
            continue
        raise ValueError("Backup key record store conflict.")
    raise ValueError("Backup key record store conflict.")


def export_key_file(db: Session) -> Path | None:
    """Write the passphrase-wrapped key file next to the backups.

    Contains no plaintext data key: it lets a reinstall unlock encrypted
    archives with the passphrase after the original database is lost.
    Every export first leaves a content-addressed copy of its own record,
    then preserves any differing record already sitting in the canonical
    file, and only then replaces the canonical file atomically. On a shared
    backup drive this keeps every installation's record recoverable even
    when two exports race, and a failed preservation raises BEFORE the old
    canonical record is touched rather than silently overwriting it.
    """
    payload = export_public_record(db)
    backup_root = get_backup_root(db)
    if payload is None or backup_root is None:
        return None
    key_path = backup_root / KEY_FILE_NAME
    _store_key_record(backup_root, payload)
    try:
        existing = json.loads(key_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        existing = None
    if isinstance(existing, dict) and isinstance(existing.get("wrapped_key"), str) and existing["wrapped_key"]:
        if existing["wrapped_key"] != payload.get("wrapped_key"):
            _store_key_record(backup_root, existing)
    _atomic_write_json(key_path, payload)
    return key_path


def _recovery_key_files(backup_root: Path) -> list[Path]:
    """The key record files a restore tries, in the order it tries them.

    The canonical file holds the current installation's record; the preserved
    `prev-` records keep the ones an export found already there, and it is one
    of those that opens an archive written before the data key changed.
    """
    paths = [backup_root / KEY_FILE_NAME]
    paths.extend(sorted(backup_root.glob(f"{PRESERVED_KEY_FILE_PREFIX}*.json")))
    return [path for path in paths if path.is_file()]


def _recovery_key_records(backup_root: Path) -> tuple[list[dict], bool, bool]:
    """Candidate exported key records: (records, saw_file, saw_unreadable).

    The canonical file comes first, then preserved records in name order,
    deduplicated by wrapped key. Unreadable files are skipped but reported.
    """
    records: list[dict] = []
    seen: set[str] = set()
    saw_file = False
    saw_unreadable = False
    for path in _recovery_key_files(backup_root):
        saw_file = True
        record = _read_record_file(path)
        if not isinstance(record, dict) or not isinstance(record.get("wrapped_key"), str):
            saw_unreadable = True
            continue
        marker = record["wrapped_key"]
        if marker in seen:
            continue
        seen.add(marker)
        records.append(record)
    return records, saw_file, saw_unreadable


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_directory(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    count = 0
    if path.exists():
        for file_path in sorted(item for item in path.rglob("*") if item.is_file()):
            relative = file_path.relative_to(path).as_posix()
            digest.update(relative.encode("utf-8"))
            digest.update(sha256_file(file_path).encode("ascii"))
            count += 1
    return digest.hexdigest(), count


def get_backup_root(db: Session) -> Path | None:
    setting = db.get(SystemSetting, BACKUP_SETTING_KEY)
    if setting is None or not setting.value.strip():
        return None
    return Path(setting.value).expanduser()


def _drive_of(path: Path) -> str:
    return path.resolve().drive.casefold()


def _nearest_existing(path: Path) -> Path:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return probe


def validate_backup_root(path_value: str, *, require_external: bool = False) -> Path:
    """Check a backup folder and create it.

    require_external defaults to False: the machine's own disk is a valid target, and that is the owner's answer today
    (Mo, 7 Dec 2026). This supersedes the earlier rule that refused the application's or the system drive.
    The refusal is kept behind require_external for the case where he does point the target at a separate drive, so
    the option stays available; it is no longer the default and nothing waits on removable media being present.
    """
    path = Path(path_value).expanduser()
    if not path.is_absolute():
        raise ValueError("Backup location must be an absolute path.")

    # Every refusal happens BEFORE anything is created: a rejected path must
    # not leave a new folder behind on the system or application drive.
    if require_external:
        if os.name == "nt":
            app_drive = _drive_of(Path(PROJECT_ROOT))
            system_drive = _drive_of(Path(os.environ.get("SystemRoot", "C:\\Windows")))
            backup_drive = _drive_of(path)
            if not backup_drive or backup_drive in {app_drive, system_drive}:
                raise ValueError("Choose a drive different from both the Windows system drive and the application drive.")
        else:
            app_device = os.stat(PROJECT_ROOT).st_dev
            backup_device = os.stat(_nearest_existing(path)).st_dev
            if app_device == backup_device:
                raise ValueError("The backup folder must be on a separate mounted drive.")

    path.mkdir(parents=True, exist_ok=True)
    if not path.is_dir() or not os.access(path, os.W_OK):
        raise ValueError("The backup location is not writable.")
    return path.resolve()


def save_backup_root(db: Session, path_value: str, actor: str) -> Path:
    path = validate_backup_root(path_value, require_external=False)
    setting = db.get(SystemSetting, BACKUP_SETTING_KEY)
    if setting is None:
        setting = SystemSetting(
            key=BACKUP_SETTING_KEY,
            value=str(path),
            updated_by=actor,
        )
        db.add(setting)
    else:
        setting.value = str(path)
        setting.updated_by = actor
        setting.updated_at = utcnow()
    db.flush()
    return path


# Mo, 22 Nov 2026 19:27 (project decisions): the program, the database and the backups live in C:\HotelHR on the
# laptop, and only the system admin may change that folder from Windows. The default used to sit under the user's
# local data, which put the backups outside that folder and moved them with every Windows user.
HOTEL_FOLDER = Path("C:/HotelHR")
BACKUP_FOLDER_NAME_IN_HOTEL_FOLDER = "backups"


def default_backup_root() -> Path:
    r"""The folder an unconfigured install backs up into: C:\HotelHR\backups on Windows, no external drive involved.

    The local-data folder is only a fallback for a machine where that folder cannot be written, and the page says so
    plainly instead of backing up somewhere else in silence (Mo's C:\HotelHR decision, 22 Nov 2026 19:27, through
    8 Dec 2026).
    """
    if IS_WINDOWS:
        preferred = HOTEL_FOLDER / BACKUP_FOLDER_NAME_IN_HOTEL_FOLDER
        try:
            preferred.mkdir(parents=True, exist_ok=True)
            if os.access(preferred, os.W_OK):
                return preferred
        except OSError:
            pass
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / DEFAULT_BACKUP_FOLDER_NAME
    return Path.home() / ".local" / "share" / DEFAULT_BACKUP_FOLDER_NAME


def default_backup_root_fell_back() -> bool:
    r"""True when the default folder is the local-data fallback instead of C:\HotelHR\backups."""
    return IS_WINDOWS and default_backup_root() != HOTEL_FOLDER / BACKUP_FOLDER_NAME_IN_HOTEL_FOLDER


def database_data_directory(db: Session) -> Path | None:
    """The PostgreSQL server's own data directory, as it reports it. None when it cannot be read."""
    try:
        value = db.execute(text("SHOW data_directory")).scalar()
    except Exception:
        return None
    return Path(str(value)) if value else None


def database_outside_hotel_folder(db: Session) -> bool:
    """True on Windows when PostgreSQL keeps its files outside C:\\HotelHR.

    Mo's 22 Nov 2026 decision puts the program, the database and the backups in C:\\HotelHR. The program does not
    install PostgreSQL, so this only reports: the install guide says where to put the data directory, and this check
    shows plainly when a running install sits somewhere else (8 Dec 2026).
    """
    if not IS_WINDOWS:
        return False
    directory = database_data_directory(db)
    if directory is None:
        return False
    try:
        directory.resolve().relative_to(HOTEL_FOLDER)
    except (ValueError, OSError):
        return True
    return False


def effective_backup_root(db: Session) -> Path:
    """The folder the next backup writes to: the one chosen on the page, or the default one when nobody chose."""
    return get_backup_root(db) or default_backup_root()


def free_space_bytes(path: Path) -> int | None:
    """Free space on the volume that holds this folder, read from its nearest existing parent. None when unreadable."""
    try:
        return shutil.disk_usage(_nearest_existing(path.expanduser())).free
    except OSError:
        return None


def backup_usage(db: Session) -> tuple[int, int]:
    """Bytes the successful archives still on disk take, and how many there are."""
    total = 0
    count = 0
    for run in db.scalars(select(BackupRun).where(BackupRun.status == "success")).all():
        if not run.archive_path:
            continue
        archive = Path(run.archive_path)
        try:
            if archive.is_file():
                total += archive.stat().st_size
                count += 1
        except OSError:
            continue
    return total, count


def is_low_space(free_bytes: int | None) -> bool:
    return free_bytes is not None and free_bytes < FREE_SPACE_WARNING_BYTES


def export_backup_folder(db: Session, backup_id: int, destination: str) -> Path:
    """Copy one verified archive, with its key file, into a dated folder on the path the user points at.

    The archive on its own cannot be restored: the key file is what opens it, and a clerk who copies only the archive
    finds that out at restore time. So both travel together into one folder, and the page then tells him plainly to
    keep the folder and remember the passphrase (Mo, 7 Dec 2026).
    """
    run = db.get(BackupRun, backup_id)
    if run is None or run.status != "success" or not run.archive_path:
        raise ValueError("archive_not_found")
    archive = Path(run.archive_path)
    if not archive.is_file():
        raise ValueError("archive_missing")
    target = Path(destination).expanduser()
    if not (destination or "").strip() or not target.is_absolute():
        raise ValueError("destination_not_absolute")
    if not target.is_dir():
        raise ValueError("destination_missing")
    if not os.access(target, os.W_OK):
        raise ValueError("destination_not_writable")
    root = effective_backup_root(db)
    encrypted = is_encrypted_archive(archive)
    key_files = _recovery_key_files(root)
    if encrypted and not key_files:
        # Half an export is worse than none: with no key record in the folder at all there is nothing a restore could
        # try, so refuse rather than hand him a folder that cannot be restored.
        raise ValueError("key_file_missing")
    # A current key that does not open this archive is not a reason to refuse. The records kept in the folder are what
    # the restore path tries, and one of them opens an archive written before the data key changed; refusing took away
    # his only off-site copy, and restoring in place is no replacement for a machine that is lost (8 Dec 2026,
    # correcting the refusal reviewer3 reported). The page says the archive was made with an older key.
    stamp = (run.created_at or datetime.now(timezone.utc)).strftime("%Y-%m-%d-%H%M")
    folder = target / f"backup-{stamp}"
    suffix = 2
    while folder.exists():
        folder = target / f"backup-{stamp}-{suffix}"
        suffix += 1
    folder.mkdir(parents=True)
    copied = folder / archive.name
    shutil.copy2(archive, copied)
    if sha256_file(copied) != sha256_file(archive):
        raise RuntimeError("The copied archive does not match the archive on disk.")
    if encrypted:
        # Every record the restore tries travels with the archive, not only the canonical one: an older archive is
        # opened by its own preserved record, and a folder carrying only the newest key opens nothing.
        for record_path in key_files:
            shutil.copy2(record_path, folder / record_path.name)
    return folder


def _existing_success_runs(db: Session) -> list[BackupRun]:
    """Success rows whose archive file is still on disk, newest first.

    The deletion guard counts files, not rows: a row whose file was removed by hand protects nothing, and a guard
    that trusted the row could let a deletion take the last restorable file (reviewer3 on 438ce82).
    """
    rows = db.scalars(
        select(BackupRun).where(BackupRun.status == "success", BackupRun.archive_path.isnot(None))
        .order_by(BackupRun.created_at.desc(), BackupRun.id.desc())
    ).all()
    existing: list[BackupRun] = []
    for run in rows:
        try:
            if Path(run.archive_path).is_file():
                existing.append(run)
        except OSError:
            continue
    return existing


def delete_backup_archive(db: Session, backup_id: int, confirmation: str) -> Path:
    """Delete one archive after the user types its file name. Never the newest verified backup.

    Nothing deletes a backup automatically (7 Dec 2026 2:50 PM, on Mo's answer): the page warns when space runs
    low and offers this cleanup, and it happens only on an explicit confirmation naming the exact file.
    """
    run = db.get(BackupRun, backup_id)
    if run is None or run.status != "success" or not run.archive_path:
        raise ValueError("archive_not_found")
    archive = Path(run.archive_path)
    existing = _existing_success_runs(db)
    newest = existing[0] if existing else None
    if newest is not None and newest.id == run.id:
        # A restore copy can be the newest file in the folder while the page's list still looks led by a daily one;
        # say which of the two is in the way instead of a bare "newest backup" (reviewer3 on 438ce82).
        if newest.backup_type == "pre_restore":
            raise ValueError("newest_restore_copy")
        raise ValueError("newest_backup")
    if (confirmation or "").strip() != archive.name:
        raise ValueError("confirmation_mismatch")
    if archive.is_file():
        archive.unlink()
    # The run keeps its history: the archive is gone, so it no longer counts as a restorable copy and the page shows
    # it as deleted rather than as a success with a missing file.
    run.archive_path = None
    run.status = "deleted"
    db.flush()
    return archive


def _find_pg_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        def _version_key(path: Path) -> tuple:
            # Numeric, not lexicographic: 17 must outrank 9.6. Non-numeric folders sort last.
            parts = re.findall(r"\d+", path.parent.parent.name)
            return (1, tuple(int(p) for p in parts)) if parts else (0, ())
        for candidate in sorted(Path("C:/Program Files/PostgreSQL").glob(f"*/bin/{name}.exe"), key=_version_key, reverse=True):
            if candidate.is_file():
                return str(candidate)
    raise FileNotFoundError(f"{name} was not found. Install PostgreSQL client tools and add them to PATH.")


def _database_args() -> tuple[list[str], dict[str, str]]:
    url = make_url(settings.database_url)
    args: list[str] = []
    # A psycopg-style ?host= query override (e.g. a Unix socket directory) wins
    # over the netloc host, matching how the application itself connects.
    query_host = (url.query or {}).get("host")
    host = str(query_host) if query_host else url.host
    if host:
        args.extend(["--host", host])
    if url.port:
        args.extend(["--port", str(url.port)])
    if url.username:
        args.extend(["--username", url.username])
    if url.database:
        args.extend(["--dbname", url.database])
    env = os.environ.copy()
    if url.password:
        env["PGPASSWORD"] = url.password
    return args, env


def _run(command: list[str], env: dict[str, str], *, cwd: Path = PROJECT_ROOT) -> None:
    result = subprocess.run(
        command,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Unknown PostgreSQL tool error").strip()
        raise RuntimeError(detail[-4000:])


def _schema_revision(db: Session) -> str | None:
    try:
        return db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    except Exception:
        return None


def _hash_zip_photos(archive: zipfile.ZipFile, prefix: str = "employee_photos/") -> tuple[str, int]:
    digest = hashlib.sha256()
    count = 0
    for name in sorted(
        item for item in archive.namelist()
        if item.startswith(prefix) and not item.endswith("/")
    ):
        relative = name.split("/", 1)[1]
        digest.update(relative.encode("utf-8"))
        digest.update(hashlib.sha256(archive.read(name)).hexdigest().encode("ascii"))
        count += 1
    return digest.hexdigest(), count


def _validate_archive_members(archive: zipfile.ZipFile) -> None:
    """Reject ambiguous, unsafe, or unexpected ZIP entries before reading/extracting."""
    seen: set[str] = set()
    for member in archive.infolist():
        name = member.filename
        if not name or "\\" in name or name.startswith(("/", "\\\\")):
            raise ValueError("Backup archive contains an unsafe file path.")
        parts = name.rstrip("/").split("/")
        if any(part in {"", ".", ".."} for part in parts) or ":" in parts[0]:
            raise ValueError("Backup archive contains an unsafe file path.")
        normalized = "/".join(parts)
        if normalized in seen:
            raise ValueError("Backup archive contains duplicate file paths.")
        seen.add(normalized)
        mode = (member.external_attr >> 16) & 0xFFFF
        if stat.S_ISLNK(mode):
            raise ValueError("Backup archive cannot contain symbolic links.")
        if normalized.startswith(LEGACY_EVIDENCE_PREFIX):
            # Plain files only: <64 hex>.xlsx directly in the folder, no directory entries.
            if member.is_dir() or not (len(parts) == 2 and _LEGACY_EVIDENCE_NAME.fullmatch(parts[1])):
                raise ValueError("Backup archive contains an unexpected file.")
        elif normalized not in {"database.dump", "manifest.json"} and not normalized.startswith("employee_photos/"):
            raise ValueError("Backup archive contains an unexpected file.")
        if normalized == "employee_photos" and not member.is_dir():
            raise ValueError("Backup photo archive path is invalid.")


def _read_manifest(archive_path: Path) -> dict:
    with zipfile.ZipFile(archive_path, "r") as archive:
        _validate_archive_members(archive)
        names = [item.filename for item in archive.infolist() if not item.is_dir()]
        if names.count("manifest.json") != 1 or names.count("database.dump") != 1:
            raise ValueError("Backup archive must contain exactly one manifest and database dump.")
        bad_file = archive.testzip()
        if bad_file:
            raise ValueError(f"Backup archive integrity check failed at {bad_file}.")
        try:
            manifest = json.loads(archive.read("manifest.json"))
        except (KeyError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError("Backup manifest is missing or invalid.") from exc
        if not isinstance(manifest, dict):
            raise ValueError("Backup manifest is invalid.")
        if manifest.get("application") != "M.Y. Business Hotel HR & Payroll System":
            raise ValueError("Backup manifest belongs to an unknown application.")
        if manifest.get("backup_type") not in {"daily", "weekly", "quarterly", "manual", "pre_restore"}:
            raise ValueError("Backup manifest contains an invalid backup type.")
        # Optional so archives written before batch 45 stay valid; once declared they must be well formed.
        declared_installation = manifest.get("installation_id")
        if declared_installation is not None:
            from app.installation import _valid_id
            if not _valid_id(declared_installation):
                raise ValueError("Backup manifest contains an invalid installation id.")
        declared_version = manifest.get("app_version")
        if declared_version is not None:
            from app.installation import version_tuple
            if version_tuple(declared_version) is None:
                raise ValueError("Backup manifest contains an invalid application version.")
        try:
            datetime.fromisoformat(manifest["created_at"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Backup manifest has an invalid creation timestamp.") from exc
        database_hash = manifest.get("database_sha256")
        photo_hash_expected = manifest.get("employee_photos_sha256")
        photo_count_expected = manifest.get("employee_photo_count")
        for value in (database_hash, photo_hash_expected):
            if not isinstance(value, str) or len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value.lower()):
                raise ValueError("Backup manifest contains an invalid SHA-256 digest.")
        if not isinstance(photo_count_expected, int) or isinstance(photo_count_expected, bool) or photo_count_expected < 0:
            raise ValueError("Backup manifest contains an invalid employee photo count.")
        dump = archive.read("database.dump")
        if hashlib.sha256(dump).hexdigest() != database_hash:
            raise ValueError("Database dump hash does not match the manifest.")
        photo_hash, photo_count = _hash_zip_photos(archive)
        if photo_hash != photo_hash_expected:
            raise ValueError("Employee photo archive hash does not match the manifest.")
        if photo_count != photo_count_expected:
            raise ValueError("Employee photo count does not match the manifest.")
        # Optional so older archives stay valid; once declared it must match, and legacy files
        # present without a declaration are refused.
        legacy_hash, legacy_count = _hash_zip_photos(archive, LEGACY_EVIDENCE_PREFIX)
        for legacy_name in archive.namelist():
            if legacy_name.startswith(LEGACY_EVIDENCE_PREFIX):
                # The name is the content digest: a mismatched name could shadow a real original.
                if hashlib.sha256(archive.read(legacy_name)).hexdigest() + ".xlsx" != legacy_name.split("/", 1)[1]:
                    raise ValueError("Legacy leave evidence file name does not match its content.")
        if "legacy_leave_evidence_sha256" in manifest or "legacy_leave_evidence_count" in manifest:
            declared_hash = manifest.get("legacy_leave_evidence_sha256")
            declared_count = manifest.get("legacy_leave_evidence_count")
            if (not isinstance(declared_hash, str) or len(declared_hash) != 64
                    or any(ch not in "0123456789abcdef" for ch in declared_hash.lower())):
                raise ValueError("Backup manifest contains an invalid SHA-256 digest.")
            if not isinstance(declared_count, int) or isinstance(declared_count, bool) or declared_count < 0:
                raise ValueError("Backup manifest contains an invalid legacy evidence count.")
            if legacy_hash != declared_hash or legacy_count != declared_count:
                raise ValueError("Legacy leave evidence does not match the manifest.")
        elif legacy_count:
            raise ValueError("Backup archive contains undeclared legacy leave evidence.")
        return manifest


DAMAGED_ARCHIVE_MESSAGE = (
    "The selected backup file is damaged and cannot be opened; choose another backup and try again."
)


def verify_backup_archive(
    archive_path: str | Path,
    expected_sha256: str | None = None,
    data_key: bytes | None = None,
) -> dict:
    try:
        return _verify_backup_archive(archive_path, expected_sha256, data_key)
    except (zipfile.BadZipFile, EOFError, zlib.error) as error:
        raise ValueError(DAMAGED_ARCHIVE_MESSAGE) from error
    except ValueError as error:
        # A truncated or corrupted archive fails its own integrity check inside the crypto layer and the manifest
        # check. The person reading the screen gets the same one sentence and the same next step.
        if str(error).startswith(("Encrypted backup integrity check failed",
                                  "Backup archive integrity check failed")):
            raise ValueError(DAMAGED_ARCHIVE_MESSAGE) from error
        raise


def _verify_backup_archive(
    archive_path: str | Path,
    expected_sha256: str | None = None,
    data_key: bytes | None = None,
) -> dict:
    path = Path(archive_path)
    if not path.is_file():
        raise FileNotFoundError("The selected backup file does not exist.")
    actual_hash = sha256_file(path)
    if expected_sha256 and actual_hash != expected_sha256:
        raise ValueError("The backup archive hash does not match its saved record.")
    if is_encrypted_archive(path):
        if data_key is None:
            raise PassphraseRequiredError("The selected backup is encrypted and needs its passphrase.")
        with tempfile.TemporaryDirectory(prefix="myhotel_verify_") as work_dir:
            plain_path = Path(work_dir) / "archive.zip"
            decrypt_file(data_key, path, plain_path)
            manifest = _read_manifest(plain_path)
    else:
        manifest = _read_manifest(path)
    if manifest.get("format_version") != 1:
        raise ValueError("Unsupported backup format version.")
    return manifest


def _restore_in_progress(db, *, attempts: int = 10, pause: float = 0.2) -> bool:
    """True while a restore holds the restore lock. Never blocks.

    A backup that runs through a restore can record a success for a database
    that is being swapped underneath it. The probe takes the same advisory key
    SHARED and non-blocking on the caller's own transaction, so it never
    collides with a lock that transaction already holds (a month close takes
    the exclusive credential lock first), and it holds the shared side until
    that transaction ends, which keeps a restore from starting mid-backup. It
    fails only against the restore's exclusive session lock, or another
    session's exclusive transaction lock, which the short bounded retry
    absorbs.
    """
    if db.get_bind().dialect.name != "postgresql":
        return False
    for attempt in range(attempts):
        if db.scalar(text("SELECT pg_try_advisory_xact_lock_shared(:key)"), {"key": RESTORE_LOCK_KEY}):
            return False
        if attempt + 1 < attempts:
            time.sleep(pause)
    return True


def create_backup(db: Session, backup_type: str, actor: str) -> BackupRun:
    if backup_type not in {"daily", "weekly", "quarterly", "manual", "pre_restore"}:
        raise ValueError("Invalid backup type.")
    created_at = datetime.now(timezone.utc)
    # A restore holds the restore lock while it swaps the database. A scheduled
    # backup used to run straight through it and record a success for a moving
    # target, so it skips instead. The pre-restore snapshot runs inside the
    # restore's own lock by construction and is never skipped.
    if backup_type != "pre_restore" and _restore_in_progress(db):
        logger.warning("Backup type=%s skipped: a restore is in progress.", backup_type)
        run = BackupRun(
            backup_type=backup_type,
            status="failed",
            size_bytes=0,
            created_at=created_at,
            initiated_by=actor,
            error_message="A backup restore is in progress; this backup was skipped.",
        )
        db.add(run)
        db.flush()
        return run
    # Mo, 7 Dec 2026: the machine's own disk is the target, and an install nobody configured backs up
    # into the default folder instead of refusing. Nothing here waits on a removable drive.
    backup_root = effective_backup_root(db)

    # New backups are always encrypted: without a configured passphrase the
    # run is refused instead of writing a readable archive to the drive.
    if not has_passphrase(db):
        run = BackupRun(
            backup_type=backup_type,
            status="failed",
            size_bytes=0,
            created_at=created_at,
            initiated_by=actor,
            error_message="Backup encryption is not set up; set the backup passphrase first.",
        )
        db.add(run)
        db.flush()
        return run

    try:
        backup_root = validate_backup_root(str(backup_root), require_external=False)
        # Fail fast and fail closed: a damaged encryption record must stop the
        # run before any work begins, never degrade the archive to plaintext.
        data_key = load_data_key(db) if has_passphrase(db) else None
        pg_dump = _find_pg_tool("pg_dump")
        pg_restore = _find_pg_tool("pg_restore")
        connection_args, env = _database_args()
        with tempfile.TemporaryDirectory(prefix="myhotel_backup_", dir=backup_root) as work_dir:
            work = Path(work_dir)
            dump_path = work / "database.dump"
            command = [
                pg_dump,
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--no-password",
                "--file",
                str(dump_path),
                *connection_args,
            ]
            _run(command, env)
            if not dump_path.is_file() or dump_path.stat().st_size == 0:
                raise RuntimeError("pg_dump did not create a non-empty database archive.")

            _run([pg_restore, "--list", str(dump_path)], env)
            database_hash = sha256_file(dump_path)
            photos_hash, photo_count = _hash_directory(PHOTO_DIRECTORY)
            legacy_hash, legacy_count = _hash_directory(LEGACY_EVIDENCE_DIRECTORY)
            from app.installation import ensure_installation_id
            from app.version import APP_VERSION

            manifest = {
                "format_version": 1,
                "application": "M.Y. Business Hotel HR & Payroll System",
                # Which installation wrote this archive and which program version did (batch 45 item 49):
                # a restore refuses another installation's archive, or one a newer program wrote.
                "installation_id": ensure_installation_id(db, actor=actor),
                "app_version": APP_VERSION,
                "backup_type": backup_type,
                "created_at": created_at.isoformat(),
                "schema_revision": _schema_revision(db),
                "database_name": make_url(settings.database_url).database,
                "database_sha256": database_hash,
                "employee_photos_sha256": photos_hash,
                "employee_photo_count": photo_count,
                "legacy_leave_evidence_sha256": legacy_hash,
                "legacy_leave_evidence_count": legacy_count,
            }
            archive_dir = backup_root / backup_type
            archive_dir.mkdir(parents=True, exist_ok=True)
            stamp = created_at.strftime("%Y%m%d_%H%M%S_%f")
            suffix = ENCRYPTED_SUFFIX if data_key else ".zip"
            archive_path = archive_dir / f"mybusinesshotel_{backup_type}_{stamp}{suffix}"
            temporary_archive = work / "verified_backup.zip"
            with zipfile.ZipFile(temporary_archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.write(dump_path, "database.dump")
                if PHOTO_DIRECTORY.exists():
                    for file_path in sorted(item for item in PHOTO_DIRECTORY.rglob("*") if item.is_file()):
                        archive.write(
                            file_path,
                            f"employee_photos/{file_path.relative_to(PHOTO_DIRECTORY).as_posix()}",
                        )
                if LEGACY_EVIDENCE_DIRECTORY.exists():
                    for file_path in sorted(item for item in LEGACY_EVIDENCE_DIRECTORY.rglob("*") if item.is_file()):
                        archive.write(
                            file_path,
                            LEGACY_EVIDENCE_PREFIX + file_path.relative_to(LEGACY_EVIDENCE_DIRECTORY).as_posix(),
                        )
                archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            with zipfile.ZipFile(temporary_archive, "r") as archive:
                if archive.testzip() is not None:
                    raise RuntimeError("The completed ZIP archive failed its integrity check.")
                verified_manifest = json.loads(archive.read("manifest.json"))
                if verified_manifest.get("database_sha256") != database_hash:
                    raise RuntimeError("The database dump hash changed during archive creation.")
            if data_key:
                encrypted_archive = work / "verified_backup.zip.enc"
                encrypt_file(data_key, temporary_archive, encrypted_archive)
                temporary_archive.unlink()
                temporary_archive = encrypted_archive
            archive_hash = sha256_file(temporary_archive)
            archive_size = temporary_archive.stat().st_size
            # Power-loss safety: the archive bytes reach disk before the name is published,
            # and the directory entry is flushed after, before any success record exists.
            _fsync_file(temporary_archive)
            _move_across_volumes(temporary_archive, archive_path)
            _fsync_directory(archive_dir)
        # Verify the exact persisted archive before recording a successful run.
        verify_backup_archive(archive_path, archive_hash, data_key)
        if data_key:
            export_key_file(db)
        # Writer default, not verified against Mo's messages (November 2026): no automatic retention deletion of
        # any backup category. Old archives are deleted manually by the user.
        run = BackupRun(
            backup_type=backup_type,
            status="success",
            archive_path=str(archive_path),
            sha256=archive_hash,
            size_bytes=archive_size,
            created_at=created_at,
            verified_at=datetime.now(timezone.utc),
            initiated_by=actor,
        )
        db.add(run)
        db.flush()
        return run
    except Exception as exc:
        run = BackupRun(
            backup_type=backup_type,
            status="failed",
            size_bytes=0,
            created_at=created_at,
            initiated_by=actor,
            error_message=str(exc)[:4000],
        )
        db.add(run)
        db.flush()
        return run


def _extract_verified_archive(
    archive_path: Path,
    destination: Path,
    expected_sha256: str | None = None,
    data_key: bytes | None = None,
) -> tuple[Path, Path]:
    verify_backup_archive(archive_path, expected_sha256, data_key)
    if is_encrypted_archive(archive_path):
        plain_archive = destination / "decrypted_backup.zip"
        decrypt_file(data_key, archive_path, plain_archive)
        archive_path = plain_archive
    destination_resolved = destination.resolve()
    with zipfile.ZipFile(archive_path, "r") as archive:
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination_resolved):
                raise ValueError("Backup archive contains an unsafe file path.")
        archive.extractall(destination)
    dump_path = destination / "database.dump"
    photos_path = destination / "employee_photos"
    if not dump_path.is_file():
        raise ValueError("The backup does not contain a database dump.")
    return dump_path, photos_path


def write_restore_marker(source: str) -> None:
    """Record that a restore is about to replace the schema, so an interrupted restore is never silent."""
    RESTORE_MARKER.parent.mkdir(parents=True, exist_ok=True)
    RESTORE_MARKER.write_text(f"{datetime.now(timezone.utc).isoformat()} {source}\n", encoding="utf-8")


def clear_restore_marker() -> None:
    RESTORE_MARKER.unlink(missing_ok=True)


def read_restore_marker() -> str | None:
    """The marker text when a restore did not finish, otherwise None."""
    try:
        return RESTORE_MARKER.read_text(encoding="utf-8").strip() or "unknown"
    except FileNotFoundError:
        return None


def _replace_photo_directory(photos_path: Path) -> None:
    """Swap the employee photo directory in one move, so a stop during the copy never leaves it empty.

    The new directory is built beside the live one and moved into place; the previous directory is removed only
    after the swap succeeded. The staging and previous names are derived from the live PHOTO_DIRECTORY at call
    time, not at import time: a caller or a test that points PHOTO_DIRECTORY somewhere else must not leave the
    swap moving between two unrelated locations, which is how a rename ends up crossing volumes on Windows."""
    live = PHOTO_DIRECTORY
    staging = live.with_name(live.name + '.restore-new')
    previous = live.with_name(live.name + '.restore-old')
    for leftover in (staging, previous):
        if leftover.exists():
            shutil.rmtree(leftover)
    staging.mkdir(parents=True, exist_ok=True)
    if photos_path.exists():
        for source in photos_path.rglob("*"):
            if source.is_file():
                target = staging / source.relative_to(photos_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    if live.exists():
        _move_across_volumes(live, previous)
    _move_across_volumes(staging, live)
    if previous.exists():
        shutil.rmtree(previous)


def _replace_public_schema(connection) -> None:
    """Terminate every other backend, then swap the public schema.

    Runs on the connection that holds the restore lock: the termination query
    excludes the backend it executes on, so the lock connection survives and
    keeps excluding credential writes while they are dropped."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )
        cursor.execute("DROP SCHEMA IF EXISTS public CASCADE")
        cursor.execute("CREATE SCHEMA IF NOT EXISTS public")


def _restore_archive_contents(
    archive_path: Path,
    backup_root: Path,
    expected_sha256: str | None = None,
    data_key: bytes | None = None,
    swap_connection=None,
) -> None:
    import sys

    from app.db import engine

    pg_restore = _find_pg_tool("pg_restore")
    connection_args, env = _database_args()
    with tempfile.TemporaryDirectory(prefix="myhotel_restore_", dir=backup_root) as work_dir:
        work = Path(work_dir)
        dump_path, photos_path = _extract_verified_archive(archive_path, work, expected_sha256, data_key)
        _run([pg_restore, "--list", str(dump_path)], env)

        # Close pooled application connections before replacing the public schema. The marker is written first:
        # from here until the restore finishes, an empty database is a restore in progress, not a fresh install.
        write_restore_marker(Path(archive_path).name)
        engine.dispose()
        if swap_connection is not None:
            _replace_public_schema(swap_connection)
        else:
            with open_direct_connection() as connection:
                _replace_public_schema(connection)

        restore_command = [
            pg_restore,
            "--no-owner",
            "--no-acl",
            "--exit-on-error",
            *connection_args,
            str(dump_path),
        ]
        _run(restore_command, env)

        _replace_photo_directory(photos_path)

        # Legacy evidence files are content-addressed originals: add the missing ones, keep every
        # file already on disk, never delete.
        legacy_path = photos_path.parent / "legacy_leave_evidence"
        if legacy_path.is_dir():
            for source in legacy_path.rglob("*"):
                if source.is_file():
                    target = LEGACY_EVIDENCE_DIRECTORY / source.relative_to(legacy_path)
                    if not target.exists():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(source, target)

        _run([sys.executable, "-m", "alembic", "upgrade", "head"], env)
        engine.dispose()
        clear_restore_marker()


def _ensure_pre_restore_run_record(
    db: Session,
    *,
    archive_path: Path,
    archive_sha256: str,
    actor: str,
) -> None:
    """Keep one successful history row for a pre-restore archive.

    A failed restore rolls the database back to the pre-restore snapshot, which
    already contains the row created before the restore started. Do not insert
    the same archive into history a second time during rollback.
    """
    existing_id = db.scalar(
        select(BackupRun.id).where(
            BackupRun.backup_type == "pre_restore",
            BackupRun.status == "success",
            BackupRun.archive_path == str(archive_path),
            BackupRun.sha256 == archive_sha256,
        ).limit(1)
    )
    if existing_id is not None:
        return

    recorded_at = datetime.now(timezone.utc)
    db.add(BackupRun(
        backup_type="pre_restore",
        status="success",
        archive_path=str(archive_path),
        sha256=archive_sha256,
        size_bytes=archive_path.stat().st_size,
        created_at=recorded_at,
        verified_at=recorded_at,
        initiated_by=actor,
    ))


_SECURITY_SETTING_KEYS = (
    "login_security",
    "recovery_security",
    "reauth_security",
    "recovery_lookup_pepper",
    # The alert destination and one-time binding nonce are credential-class
    # state: the CURRENT binding must survive a restore (no destination
    # revert, no nonce revival, no lost concurrent bind).
    "telegram_alerts",
)


def _neutralize_revived_bind_nonce(db, *, actor: str) -> None:
    """Neutralize a one-time Telegram bind nonce revived from the archive.

    When no pre-restore telegram setting was carried over (fresh install, or
    a restore over a system where alerts were never configured), the
    archive's bind nonce comes back live: anyone holding an old unconsumed
    deep link could bind a new chat and receive alerts. Clear the nonce and
    mark it consumed; the archive's existing alert destination (the owner's
    own historical chat) stays, and a fresh link can always be issued.
    """
    import json

    from app.models import SystemSetting

    setting = db.get(SystemSetting, "telegram_alerts")
    if setting is None or not setting.value:
        return
    try:
        record = json.loads(setting.value)
    except ValueError:
        return
    if not isinstance(record, dict) or not record.get("bind_nonce"):
        return
    record["bind_nonce"] = ""
    record["bind_nonce_expires_at"] = ""
    record["bind_nonce_used"] = True
    setting.value = json.dumps(record, ensure_ascii=False)
    setting.updated_by = actor


def _capture_security_state(db) -> dict:
    """Snapshot the current credential state before a restore replaces the
    database. Restoring an old archive must not roll authentication back to
    archive time: passwords rotated after the backup would become valid
    again, consumed recovery codes would resurrect, and throttles would
    reset. Captured in the same process so nothing sensitive touches disk;
    the pre-restore archive is the crash fallback."""
    from app.models import AdminAccount, RecoveryCode, SystemSetting

    all_accounts = db.scalars(select(AdminAccount)).all()
    accounts = {
        a.username: {
            "password_hash": a.password_hash,
            "session_version": a.session_version,
            "active": a.active,
            "must_change_password": a.must_change_password,
            "role": a.role,
            "display_name": a.display_name,
            "pending_credential_reset": a.pending_credential_reset,
        }
        for a in all_accounts
    }
    id_to_username = {a.id: a.username for a in all_accounts}
    codes = []
    for row in db.scalars(select(RecoveryCode)).all():
        codes.append({
            "username": id_to_username.get(row.admin_account_id),
            "code_hash": row.code_hash,
            "code_lookup": row.code_lookup,
            "created_at": row.created_at,
            "used_at": row.used_at,
        })
    settings_state = {}
    for key in _SECURITY_SETTING_KEYS:
        setting = db.get(SystemSetting, key)
        if setting is not None:
            settings_state[key] = setting.value
    # Per-account login counters (one row per account name) carry over like the old single counter.
    from app.login_security import LOGIN_KEY_PREFIX
    for setting in db.scalars(select(SystemSetting).where(SystemSetting.key.like(LOGIN_KEY_PREFIX + "%"))).all():
        settings_state[setting.key] = setting.value
    return {"accounts": accounts, "codes": codes, "settings": settings_state}


def _reapply_security_state(db, snapshot: dict, *, actor: str) -> None:
    """Re-apply the pre-restore credential state onto the restored database,
    so the restore returns business data without rolling back passwords,
    recovery-code consumption, lockout counters, or the lookup pepper.
    Accounts and codes created after the backup are kept; codes invalidated
    since the backup stay invalid."""
    from app.models import AdminAccount, RecoveryCode, SystemSetting

    accounts_state = snapshot["accounts"]
    restored_accounts = {a.username: a for a in db.scalars(select(AdminAccount)).all()}
    for username, state in accounts_state.items():
        account = restored_accounts.get(username)
        if account is None:
            # The account was created after the backup (or the restore runs on
            # a fresh install whose bootstrap admin is absent from the
            # archive). Build it fully BEFORE adding: password_hash is NOT
            # NULL, so flushing a partially-populated row crashes here — after
            # the schema was already replaced — instead of recreating the
            # account. (created_at restarts at now; audit history keys on the
            # username, not this timestamp.)
            account = AdminAccount(
                username=username,
                password_hash=state["password_hash"],
                session_version=state["session_version"],
                active=state["active"],
                must_change_password=state["must_change_password"],
                role=state["role"],
                display_name=state["display_name"],
                pending_credential_reset=state["pending_credential_reset"],
            )
            db.add(account)
        else:
            account.password_hash = state["password_hash"]
            account.session_version = state["session_version"]
            account.active = state["active"]
            account.must_change_password = state["must_change_password"]
            account.role = state["role"]
            account.display_name = state["display_name"]
            account.pending_credential_reset = state["pending_credential_reset"]
    db.flush()
    restored_accounts = {a.username: a for a in db.scalars(select(AdminAccount)).all()}

    db.execute(delete(RecoveryCode))
    for row in snapshot["codes"]:
        owner = restored_accounts.get(row["username"] or "")
        if owner is None:
            continue
        db.add(RecoveryCode(
            admin_account_id=owner.id,
            code_hash=row["code_hash"],
            code_lookup=row["code_lookup"],
            created_at=row["created_at"],
            used_at=row["used_at"],
        ))
    # The archive's per-account login counters must not revive: only the pre-restore ones stay.
    from app.login_security import LOGIN_KEY_PREFIX
    for stale in db.scalars(select(SystemSetting).where(SystemSetting.key.like(LOGIN_KEY_PREFIX + "%"))).all():
        db.delete(stale)
    db.flush()
    for key, value in snapshot["settings"].items():
        db.merge(SystemSetting(key=key, value=value, updated_by=actor))


def _clear_restore_failure_note(backup_root: Path) -> None:
    try:
        (backup_root / LAST_RESTORE_FAILURE_FILE).unlink()
    except OSError:
        pass


def _write_restore_failure_note(backup_root: Path, pre_restore_path: Path, *, rolled_back: bool) -> None:
    """Remember where the pre-restore archive is so the failure screen can show it.

    A file next to the backups, not a database row: when the rollback itself
    fails the database may be half-restored. Best effort, never raises."""
    try:
        _atomic_write_json(backup_root / LAST_RESTORE_FAILURE_FILE, {
            "pre_restore_archive": str(pre_restore_path),
            "rolled_back": rolled_back,
            "failed_at": datetime.now(timezone.utc).isoformat(),
        })
    except OSError:
        pass


def read_restore_failure_note(backup_root: Path | None) -> dict | None:
    """The note written by the latest failed restore, or None.

    Only an existing archive inside the backup folder is ever reported."""
    if backup_root is None:
        return None
    try:
        note = json.loads((backup_root / LAST_RESTORE_FAILURE_FILE).read_text(encoding="utf-8"))
        archive = Path(note["pre_restore_archive"]).resolve()
        if not archive.is_file() or not archive.is_relative_to(backup_root.resolve()):
            return None
        return {"pre_restore_archive": str(archive), "rolled_back": bool(note.get("rolled_back"))}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def restore_backup(
    archive_path: str | Path,
    expected_sha256: str,
    *,
    actor: str,
    reason: str,
    passphrase: str | None = None,
) -> dict:
    """Restore a verified archive after first creating a separate pre-restore backup.

    All-or-nothing: the archive contents swap AND the post-restore security
    finalization (credential carry-over, archive-only account lock, disaster
    gates, audit) run inside the same rollback window, so any failure returns
    the database to the pre-restore archive instead of leaving archive-time
    credentials live."""
    from app.db import SessionLocal
    from app.models import AuditLog

    if not reason.strip():
        raise ValueError("A restore reason is required.")
    selected = Path(archive_path).resolve()
    with SessionLocal() as db:
        backup_root = get_backup_root(db)
    if backup_root is None:
        raise ValueError("External backup location is not configured.")
    backup_root = backup_root.resolve()
    # A note left by an earlier failed restore must never be shown for this one.
    _clear_restore_failure_note(backup_root)
    with SessionLocal() as db:
        # The pre-restore snapshot is encrypted with THIS install's current
        # data key, which can differ from the selected archive's key (fresh
        # install that already has its own passphrase). The rollback path must
        # use the install's key, never the archive's.
        target_data_key = load_data_key(db) if has_passphrase(db) else None
    data_key: bytes | None = None
    selected_public_record = None
    if is_encrypted_archive(selected):
        if not passphrase:
            raise PassphraseRequiredError("The selected backup is encrypted; enter the backup passphrase to restore it.")
        with SessionLocal() as db:
            # Unwrap with the owner's passphrase and keep the data key in memory,
            # since the schema (and its settings) is dropped during the restore.
            try:
                db_data_key: bytes | None = unwrap_data_key_for_restore(db, passphrase)
                db_public_record = export_public_record(db)
                db_error: ValueError | None = None
            except ValueError as exc:
                db_data_key = None
                db_error = exc
        if db_data_key is not None and encrypted_archive_accepts_key(db_data_key, selected):
            data_key = db_data_key
            selected_public_record = db_public_record
        else:
            # The install's own record does not open this archive (or the
            # database has none): disaster recovery via the key files kept next
            # to the backups. The canonical file holds the latest installation's
            # record; records preserved before an overwrite are tried too, and
            # the one that actually opens this archive wins.
            records, saw_file, saw_unreadable = _recovery_key_records(backup_root)
            unwrapped_any = False
            for record in records:
                try:
                    candidate = unwrap_data_key_from_record(record, passphrase)
                except ValueError:
                    continue
                unwrapped_any = True
                if encrypted_archive_accepts_key(candidate, selected):
                    data_key = candidate
                    selected_public_record = record
                    break
            if data_key is None:
                if db_data_key is not None and records:
                    # The typed passphrase opens THIS install's own key (a fresh
                    # install set its own passphrase) and no key record kept
                    # beside the backups opens this archive: it is the wrong
                    # passphrase for this archive. Say so, instead of the
                    # misleading integrity-check failure.
                    raise WrongPassphraseOrArchiveError("كلمة سر التشفير غير صحيحة أو ملف النسخة تالف.")
                elif db_data_key is not None:
                    # As before, let archive verification report the failure.
                    data_key = db_data_key
                elif not saw_file:
                    raise db_error
                elif not records and saw_unreadable:
                    raise ValueError("Backup encryption key file is invalid.")
                elif unwrapped_any:
                    raise ValueError("None of the preserved backup key records opens this archive.")
                else:
                    raise WrongPassphraseError("كلمة سر التشفير غير صحيحة.")
    else:
        # The pre-restore snapshot is encrypted when a passphrase is set,
        # so the rollback path needs the data key even for plain archives.
        data_key = target_data_key
    manifest = verify_backup_archive(selected, expected_sha256, data_key)
    if not selected.is_relative_to(backup_root):
        raise ValueError("The selected archive is outside the configured backup drive.")
    # Another installation's archive, or one a newer program wrote, is refused here: before the pre-restore
    # snapshot, before the lock, before anything is swapped (batch 45 item 49).
    from app.installation import assert_restore_compatible, running_installation_id
    from app.version import APP_VERSION
    with SessionLocal() as db:
        this_installation = running_installation_id(db)
    assert_restore_compatible(manifest, running_installation_id=this_installation, running_version=APP_VERSION)



    with hold_restore_lock() as lock_connection:
        with SessionLocal.begin() as db:
            pre_restore = create_backup(db, "pre_restore", actor)
            if pre_restore.status != "success" or not pre_restore.archive_path:
                raise RuntimeError("A verified pre-restore backup could not be created; restore was cancelled.")
            pre_restore_id = pre_restore.id
            pre_restore_path = Path(pre_restore.archive_path)
            pre_restore_hash = pre_restore.sha256
            security_snapshot = _capture_security_state(db)

        completed_at = datetime.now(timezone.utc)
        # The session-level restore lock stays held across the swap, the
        # finalization AND any rollback below: no credential write can land in
        # between, and archived credentials are never usable mid-restore.
        try:
            _restore_archive_contents(selected, backup_root, expected_sha256, data_key, swap_connection=lock_connection)
            # Credential carry-over, the archive-only account lock, disaster-path
            # neutralization and the audit trail are part of the restore itself:
            # if ANY of them fails after the schema was replaced, the database
            # rolls back to the pre-restore archive below. A restore is
            # all-or-nothing; it never leaves archive credentials live.
            _finalize_restored_security(
                selected=selected,
                security_snapshot=security_snapshot,
                actor=actor,
                reason=reason,
                manifest_created_at=manifest.get("created_at"),
                pre_restore_path=pre_restore_path,
                pre_restore_hash=pre_restore_hash,
                completed_at=completed_at,
                recovery_login_material=(selected_public_record, data_key, expected_sha256) if selected_public_record is not None else None,
            )
        except Exception as restore_error:
            try:
                _restore_archive_contents(pre_restore_path, backup_root, pre_restore_hash, target_data_key, swap_connection=lock_connection)
                with SessionLocal.begin() as db:
                    _ensure_pre_restore_run_record(
                        db,
                        archive_path=pre_restore_path,
                        archive_sha256=pre_restore_hash,
                        actor=actor,
                    )
                    db.add(AuditLog(
                        actor=actor,
                        action="backup_restore_rolled_back",
                        entity_type="backup_run",
                        entity_id=str(pre_restore_id),
                        old_value=str(selected),
                        new_value=str(pre_restore_path),
                        reason=f"Restore failed and previous database was restored: {restore_error}"[:4000],
                    ))
            except Exception as rollback_error:
                _write_restore_failure_note(backup_root, pre_restore_path, rolled_back=False)
                raise RuntimeError(
                    f"Restore failed: {restore_error}. Automatic rollback also failed: "
                    f"{rollback_error}. Preserve pre-restore archive: {pre_restore_path}"
                ) from rollback_error
            # The previous database is back in place, so the restore is no longer in progress.
            clear_restore_marker()
            _write_restore_failure_note(backup_root, pre_restore_path, rolled_back=True)
            raise RuntimeError(
                f"Restore failed; the previous database was restored from {pre_restore_path}: {restore_error}"
            ) from restore_error

    restore_log = {
        "restored_at": completed_at.isoformat(),
        "actor": actor,
        "reason": reason.strip(),
        "archive_path": str(selected),
        "archive_sha256": expected_sha256,
        "backup_created_at": manifest.get("created_at"),
        "pre_restore_archive": str(pre_restore_path),
    }
    with (backup_root / "restore_history.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(restore_log, ensure_ascii=False) + "\n")
    return restore_log


def _finalize_restored_security(
    *,
    selected: Path,
    security_snapshot: dict,
    actor: str,
    reason: str,
    manifest_created_at,
    pre_restore_path: Path,
    pre_restore_hash: str,
    completed_at: datetime,
    recovery_login_material=None,
) -> None:
    """Carry the pre-restore credential state onto the restored database, lock
    archive-only accounts, arm the disaster gates and write the audit trail.

    Runs inside restore_backup's rollback window: any failure here aborts the
    whole restore and the database returns to the pre-restore archive, so a
    crash can never leave the schema replaced with archive credentials live.
    """
    from app.db import SessionLocal
    from app.models import AdminAccount, AdminSession, AuditLog, RecoveryCode, SystemSetting

    with SessionLocal.begin() as db:
        # Bump the restore epoch FIRST: any request authenticated against the
        # pre-restore database carries the old epoch and is refused (409) at
        # the credential write lock, so it cannot mutate an account whose
        # numeric id now belongs to a different user in the restored data.
        # Timestamp + random suffix: strictly different from any prior value.
        restore_epoch = f"{int(completed_at.timestamp())}-{secrets.token_hex(3)}"
        db.merge(SystemSetting(
            key=RESTORE_EPOCH_KEY,
            value=restore_epoch,
            updated_by=actor,
        ))
        # A restore rolls the whole security state back to archive time, which
        # would otherwise resurrect sessions terminated after the backup (the
        # signing secret is unchanged). Drop every live session record so all
        # accounts sign in again on the restored state.

        # Mo, 5 Dec 2026 00:46 : a restored secondary device stops syncing and is paired with the main
        # device again. The epoch bump above already refuses its next push and pull; this row is what says why, and it
        # keeps the device from retrying as if nothing happened.
        if settings.sync_enabled and settings.sync_device_role == "secondary":
            from app.sync_repair import mark_repair_required
            mark_repair_required(db, actor=actor, at=completed_at.isoformat())
            db.add(AuditLog(
                actor=actor,
                action="sync_repair_required_after_restore",
                entity_type="sync_device",
                entity_id=settings.sync_device_id[:64],
                reason="Secondary device restored: sync stopped until it is paired with the main device again.",
            ))
        db.execute(delete(AdminSession))
        from app.recovery_login_proof import clear_proof, install_proof
        clear_proof(db, actor=actor)
        if security_snapshot["accounts"]:
            # Live-database restore: the pre-restore credential state is
            # carried over, so passwords, recovery-code consumption, throttle
            # counters and the lookup pepper do NOT roll back to archive time
            # and nothing that was revoked or consumed can be replayed.
            _reapply_security_state(db, security_snapshot, actor=actor)
            # Archive-resurrected accounts — present in the archive but absent
            # from the pre-restore state (deleted after the backup, or restored
            # onto a fresh install that only has its bootstrap admin) — must
            # NOT authenticate with archive-time credentials: a stolen old
            # password would walk straight in, and must_change alone only
            # confines AFTER login. Owner-approved (2026-11-23): they stay
            # locked (active=False) until the current admin re-enables each
            # one and resets its password through the existing audited flows.
            # Their recovery codes are already gone: the reapply above wipes
            # the table and recreates only the snapshot's codes; the delete
            # below is explicit defense in depth.
            snapshot_usernames = set(security_snapshot["accounts"])
            resurrected = [
                account
                for account in db.scalars(select(AdminAccount)).all()
                if account.username not in snapshot_usernames
            ]
            if resurrected:
                resurrected_ids = [account.id for account in resurrected]
                for account in resurrected:
                    account.active = False
                    account.must_change_password = True
                    # The archive-time password hash is still on the row, so a
                    # bare re-activation would let a stolen old password sign
                    # in once (must_change only confines AFTER login). The
                    # flag makes the accounts page refuse plain re-activation:
                    # the account only comes back through the audited reset
                    # flow, which destroys the old hash and activates it.
                    account.pending_credential_reset = True
                db.execute(delete(RecoveryCode).where(RecoveryCode.admin_account_id.in_(resurrected_ids)))
                db.add(AuditLog(
                    actor=actor,
                    action="restore_resurrected_accounts_locked",
                    entity_type="backup_archive",
                    entity_id=str(selected.name)[:80],
                    new_value=", ".join(sorted(account.username for account in resurrected))[:4000],
                    reason="Archive-only accounts locked pending current-admin re-enable and password reset.",
                ))
            db.add(AuditLog(
                actor=actor,
                action="restore_credentials_carried_over",
                entity_type="backup_archive",
                entity_id=str(selected.name)[:80],
                reason="Credential state kept from before the restore; nothing rolled back.",
            ))
            if "telegram_alerts" not in (security_snapshot.get("settings") or {}):
                # No current telegram binding to carry: the archive's one-time
                # bind nonce must not come back live.
                _neutralize_revived_bind_nonce(db, actor=actor)
        else:
            # Disaster path (fresh install / no pre-existing accounts): the
            # archive's credentials are the only ones that exist. Every account
            # must set a fresh password at its next login (the restored
            # password still signs in, so nobody is locked out), and the
            # system administrator is confined to the accounts page until
            # recovery codes are regenerated.
            db.execute(update(AdminAccount).values(must_change_password=True))
            db.merge(SystemSetting(
                key="post_restore_regen_required",
                value=completed_at.isoformat(),
                updated_by=actor,
            ))
            # The archive's old credentials are all that exists here, so a
            # stolen old password or consumed code could authenticate before
            # the owner does. The backup passphrase is an offline secret the
            # restorer provably holds (an encrypted archive cannot be restored
            # without it), so the first post-restore login must present it.
            from app.backup_crypto import has_passphrase as _has_backup_passphrase
            if _has_backup_passphrase(db):
                db.merge(SystemSetting(
                    key="post_restore_passphrase_required",
                    value=completed_at.isoformat(),
                    updated_by=actor,
                ))
            if recovery_login_material is not None:
                public_record, selected_key, selected_sha256 = recovery_login_material
                install_proof(db, record=public_record, data_key=selected_key,
                              archive_sha256=selected_sha256,
                              restore_epoch=restore_epoch, actor=actor)
            # Disaster path revives the archive's bind nonce; a stale deep
            # link must not be able to bind a new chat and receive alerts.
            _neutralize_revived_bind_nonce(db, actor=actor)
        _ensure_pre_restore_run_record(
            db,
            archive_path=pre_restore_path,
            archive_sha256=pre_restore_hash,
            actor=actor,
        )
        db.add(AuditLog(
            actor=actor,
            action="backup_restored",
            entity_type="backup_archive",
            # entity_id is VARCHAR(80): the filename identifies the archive; the
            # full path can exceed the column on real backup-drive locations.
            entity_id=str(selected.name)[:80],
            old_value=None,
            new_value=str(manifest_created_at),
            reason=reason.strip(),
        ))

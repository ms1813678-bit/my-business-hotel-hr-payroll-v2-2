"""Which installation a backup came from, and whether this program may restore it.

Main, 6 Dec 2026 (batch 45 item 49, the option Mo's inventory recorded as decided): the backup manifest carries the
installation id and the application version, and a restore refuses a backup from a different installation or one
made by a newer program than the running one.

The installation id is created lazily, the first time this installation writes a backup, and stored in the settings
table. It therefore travels inside every archive this installation makes, and a restore that replaces the schema
brings the archive's id with it. A fresh installation that has never written a backup has no id yet: that is the
disaster-recovery case (a reinstall restoring its own archive), so the restore is allowed and the archive's id
becomes this installation's. An installation that has its own id refuses somebody else's archive.
"""
import re
import secrets

from sqlalchemy.orm import Session

from app.models import SystemSetting

INSTALLATION_ID_KEY = "installation_id"

DIFFERENT_INSTALLATION = (
    "هذه النسخة الاحتياطية من تثبيت آخر للبرنامج ولا يمكن استرجاعها هنا. "
    "استرجع نسخة أنشأها هذا التثبيت."
)
NEWER_APPLICATION = (
    "هذه النسخة الاحتياطية أُنشئت بإصدار أحدث من البرنامج. حدّث البرنامج ثم أعد المحاولة."
)


def _valid_id(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def running_installation_id(db: Session) -> str | None:
    """The id this installation already has, or None when it has never written a backup."""
    row = db.get(SystemSetting, INSTALLATION_ID_KEY)
    value = getattr(row, "value", None)
    return value if _valid_id(value) else None


def ensure_installation_id(db: Session, *, actor: str) -> str:
    """Return this installation's id, creating it once. Called when a backup is written."""
    existing = running_installation_id(db)
    if existing is not None:
        return existing
    created = secrets.token_hex(16)
    row = db.get(SystemSetting, INSTALLATION_ID_KEY)
    if row is None:
        db.add(SystemSetting(key=INSTALLATION_ID_KEY, value=created, updated_by=actor))
    else:
        row.value = created
        row.updated_by = actor
    db.flush()
    return created


def version_tuple(value: str) -> tuple[int, ...] | None:
    """Parse a dotted version into comparable integers; None when it is not one."""
    if not isinstance(value, str) or re.fullmatch(r"\d+(?:\.\d+)*", value.strip()) is None:
        return None
    return tuple(int(part) for part in value.strip().split("."))


def assert_restore_compatible(manifest: dict, *, running_installation_id: str | None, running_version: str) -> None:
    """Refuse an archive from another installation, or one a newer program wrote.

    Archives written before this rule carry neither field and keep restoring exactly as they did.
    """
    declared_id = manifest.get("installation_id")
    if _valid_id(declared_id) and running_installation_id is not None and declared_id != running_installation_id:
        raise ValueError(DIFFERENT_INSTALLATION)
    declared_version = manifest.get("app_version")
    if declared_version is not None:
        archive_version = version_tuple(declared_version)
        running = version_tuple(running_version)
        if archive_version is None:
            raise ValueError("Backup manifest contains an invalid application version.")
        if running is not None and archive_version > running:
            raise ValueError(NEWER_APPLICATION)

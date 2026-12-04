"""A secondary device that has been restored stops syncing until it is paired with the main device again.

Mo, 5 Dec 2026 00:46 (through Main, answer "1" on item 51): after a restore on a secondary device, that device stops
syncing and requires re-pairing with the main device, and a warning is shown before the restore. The warning lives on the
restore confirmation screen; this module holds the device-side state that stops the sync.
"""
from __future__ import annotations

from sqlalchemy import select

from app.models import SystemSetting

SYNC_REPAIR_KEY = "sync_repair_required"


def mark_repair_required(db, *, actor: str, at: str) -> None:
    """Record that this device must be paired again before it syncs anything."""
    db.merge(SystemSetting(key=SYNC_REPAIR_KEY, value=at, updated_by=actor))


def repair_required(db) -> bool:
    return db.scalar(select(SystemSetting.value).where(SystemSetting.key == SYNC_REPAIR_KEY)) is not None

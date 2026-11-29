"""One-off journal of identity values that existed before they started to sync (Mo Q3, relayed 29 Nov).

national_id and fingerprint_id were never journaled, so devices would only learn values changed AFTER the switch. This
writes one main-device `set` row (old None) for each employee value that has none yet. Idempotent: an employee field that
already has any journal row is skipped, and empty values write nothing. Service code, no route. Caller owns the transaction
and commits; then main numbers the rows at the next pull. Writer default: run once by the administrator after deploy."""
from __future__ import annotations

from sqlalchemy import select

from app.models import Employee, SyncChangeLog
from app.restore_lock import read_restore_epoch
from app.sync_change_log import record_change

BACKFILL_FIELDS = ("national_id", "fingerprint_id")


def journal_existing_identity_values(db, *, main_device_id):
    """Returns the number of rows written."""
    epoch = read_restore_epoch(db)
    written = 0
    for emp in db.scalars(select(Employee).where(Employee.sync_uid.is_not(None)).order_by(Employee.id)).all():
        for field in BACKFILL_FIELDS:
            value = getattr(emp, field)
            if value is None or not str(value).strip():
                continue
            if db.scalar(select(SyncChangeLog.id).where(SyncChangeLog.entity == "employees", SyncChangeLog.uid == emp.sync_uid,
                                                       SyncChangeLog.field == field).limit(1)) is not None:
                continue
            record_change(db, device_id=main_device_id, entity="employees", uid=emp.sync_uid, field=field,
                          old=None, new=value, restore_epoch=epoch)
            written += 1
    return written

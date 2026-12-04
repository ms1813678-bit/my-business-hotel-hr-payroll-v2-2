"""Department Excel adapter for the three-source comparison (U7).

The department managers' file is the third source (Mo, 4 Dec 2026 18:10). Management has no shift schedule, so for
management employees this is the only source that speaks. The adapter states what the department wrote for one
employee on one work date and nothing else.

Read-only: facts only, never a register entry, an attendance change, a balance or any wording. The rest of the
workbook (balances, carry, service) never leaves the server; this module returns the day code alone.

The facts come from the persisted returned-file receipt (DepartmentWorkbookPreparation, the row
app.department_workbook_store.prepare_return writes and app.department_file_auto applies), never from re-parsing
uploaded bytes. A receipt counts only when:
  - its export was not invalidated (an invalidated workbook is no longer the department's answer);
  - its export belongs to the current restore epoch, so a receipt from before a database restore, whose numeric
    employee ids may now belong to other people, is not read at all;
  - the stored evidence still matches its own sha256, so a changed or unverified receipt is not evidence.
Newest verified receipt wins for an employee-day: a re-returned file replaces the earlier code for that day
instead of adding a second fact, and the same bytes returned twice stay one receipt (prepare_return is
idempotent), so a re-import cannot double count. A blank cell in the newest file withdraws the earlier code,
because blank means unrecorded.
"""
from __future__ import annotations

from datetime import date
from hashlib import sha256

from sqlalchemy import select

from app.department_workbook_store import decode_receipt_evidence
from app.models import DepartmentWorkbookExport, DepartmentWorkbookPreparation
from app.restore_lock import read_restore_epoch
from app.threeway_types import DayFacts

SOURCE = "department"
PRESENT_CODE = "P"
LEAVE_CODES: tuple[str, ...] = ("A", "S", "U", "H", "W")


def facts_for_month(db, period_start: date, period_end: date) -> dict[tuple[int, date], DayFacts]:
    """What the returned department files say for every employee-day inside the period."""
    if type(period_start) is not date or type(period_end) is not date:
        raise ValueError("Explicit calendar period required.")
    if period_start > period_end:
        raise ValueError("Explicit calendar period required.")
    facts: dict[tuple[int, date], DayFacts] = {}
    for preparation_id, days in _verified_receipts(db):
        for row in days:
            work_date = date.fromisoformat(row["date"])
            if not period_start <= work_date <= period_end:
                continue
            key = (row["employee_id"], work_date)
            code = row["code"]
            if code is None:
                facts.pop(key, None)
                continue
            if code == PRESENT_CODE:
                facts[key] = DayFacts(source=SOURCE, employee_id=row["employee_id"], work_date=work_date,
                                      present=True, evidence_ref=str(preparation_id))
            elif code in LEAVE_CODES:
                facts[key] = DayFacts(source=SOURCE, employee_id=row["employee_id"], work_date=work_date,
                                      leave_code=code, evidence_ref=str(preparation_id))
    return facts


def _verified_receipts(db):
    """Every readable receipt in arrival order, with its saved day rows. Oldest first so the newest wins."""
    epoch = read_restore_epoch(db)
    epoch_filter = (DepartmentWorkbookExport.restore_epoch.is_(None) if epoch is None
                    else DepartmentWorkbookExport.restore_epoch == epoch)
    rows = db.execute(
        select(DepartmentWorkbookPreparation.id, DepartmentWorkbookPreparation.evidence_json,
               DepartmentWorkbookPreparation.evidence_sha256)
        .join(DepartmentWorkbookExport, DepartmentWorkbookExport.id == DepartmentWorkbookPreparation.export_id)
        .where(epoch_filter,
               DepartmentWorkbookExport.invalidated_at.is_(None),
               DepartmentWorkbookPreparation.evidence_sha256.is_not(None))
        .order_by(DepartmentWorkbookPreparation.created_at, DepartmentWorkbookPreparation.id)).all()
    receipts = []
    for row in rows:
        text = row.evidence_json
        if not isinstance(text, str) or sha256(text.encode()).hexdigest() != row.evidence_sha256:
            continue
        try:
            days = decode_receipt_evidence(text)
        except (ValueError, TypeError):
            continue
        receipts.append((row.id, days))
    return receipts

"""Which carry/zero receipt is ACTIVE for an employee/type/year.

Receipts are append-only. A reversal (leave_consumption_reversals) never edits the
receipt; the active receipt is the one with the highest sequence, and only when it
has no reversal. Every by-year lookup must go through this module.
"""
from sqlalchemy import select

from app.models import LeaveCarryAllocation, LeaveConsumptionReversal, LeaveZeroDecision

MODELS = {'carry': LeaveCarryAllocation, 'zero': LeaveZeroDecision}


def is_reversed(db, kind, receipt_id):
    return db.scalar(select(LeaveConsumptionReversal.id).where(
        LeaveConsumptionReversal.kind == kind, LeaveConsumptionReversal.receipt_id == receipt_id)) is not None


def reversed_receipt_ids(db, kind, employee_id=None):
    query = select(LeaveConsumptionReversal.receipt_id).where(LeaveConsumptionReversal.kind == kind)
    if employee_id is not None:
        query = query.where(LeaveConsumptionReversal.employee_id == employee_id)
    return set(db.scalars(query).all())


def latest_receipt(db, kind, employee_id, leave_type_id, source_year):
    """Highest-sequence receipt, reversed or not (None when none exists)."""
    model = MODELS[kind]
    return db.scalar(select(model).where(model.employee_id == employee_id, model.leave_type_id == leave_type_id,
        model.source_year == source_year).order_by(model.sequence.desc()).limit(1)
        .execution_options(populate_existing=True))


def active_receipt(db, kind, employee_id, leave_type_id, source_year):
    row = latest_receipt(db, kind, employee_id, leave_type_id, source_year)
    return None if row is None or is_reversed(db, kind, row.id) else row


def active_carry(db, employee_id, leave_type_id, source_year):
    return active_receipt(db, 'carry', employee_id, leave_type_id, source_year)


def active_zero(db, employee_id, leave_type_id, source_year):
    return active_receipt(db, 'zero', employee_id, leave_type_id, source_year)


def require_active(db, kind, receipt_id):
    """Refuse to build anything new on a reversed receipt."""
    if is_reversed(db, kind, receipt_id):
        raise ValueError('This carry or zero election was reversed; it can no longer be used.')


def active_rows(db, kind, employee_id, leave_type_id=None):
    """All active receipts of an employee (optionally one type), for listings."""
    model = MODELS[kind]
    query = select(model).where(model.employee_id == employee_id)
    if leave_type_id is not None:
        query = query.where(model.leave_type_id == leave_type_id)
    gone = reversed_receipt_ids(db, kind, employee_id)
    return [row for row in db.scalars(query).all() if row.id not in gone]


def has_active_for_year(db, employee_id, year):
    """True when any carry or zero receipt of the employee for the source year is not reversed."""
    for kind, model in MODELS.items():
        gone = reversed_receipt_ids(db, kind, employee_id)
        for row in db.scalars(select(model).where(model.employee_id == employee_id, model.source_year == year)).all():
            if row.id not in gone:
                return True
    return False

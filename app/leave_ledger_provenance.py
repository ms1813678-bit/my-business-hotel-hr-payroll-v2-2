"""One place that answers "is this ledger row proven source?".

Every close, carry, cash-out and settlement path used to build its own whitelist of
proven ledger types, and each one forgot a type: confirmed leave rows were missing
from the monthly close (25 Nov / 4 Dec 2026 guards) and from the carry source
(9 Dec 2026), which made the monthly close, the annual close and the carry
impossible for any employee who had taken confirmed leave. The types are now named
here once, and the whitelist builders read from here instead of listing types.
"""
from fractions import Fraction

from sqlalchemy import select

from app.leave_exact_amount import as_fraction, ledger_amount
from app.models import LeaveBalanceTransaction, LeaveRecord

# The ledger rows a leave request writes: one leave_use per earning year it covers, and
# the matching leave_reversal rows when the request is cancelled.
LEAVE_REQUEST_TYPES = ('leave_use', 'leave_reversal')

CANONICAL_TYPES = {'annual': 'A', 'weekly_rest': 'W', 'official_holiday': 'H'}


def _type_ids(leave_type_id):
    """One leave type, several, or all of them (None)."""
    if leave_type_id is None:
        return None
    if isinstance(leave_type_id, int):
        return [leave_type_id]
    ids = [value for value in leave_type_id]
    return ids or None


def verified_leave_request_ledger_ids(db, employee_id, leave_type_id=None):
    """Ledger ids a confirmed or cancelled leave request wrote, proven against that request.

    A request that crosses the year boundary writes one row per earning year, so the proof is
    the sum of the request's own rows against the days it charged, never one row's days.
    A confirmed request proves its use rows; a cancelled request proves its use rows only
    together with the reversal rows that cancel them. A draft proves nothing. A request whose
    rows do not add up to the days it charged proves nothing either: it is left unproven for
    the caller to refuse, never silently accepted.
    """
    if type(employee_id) is not int or employee_id < 1:
        raise ValueError('Existing employee required for leave request provenance.')
    query = select(LeaveRecord).where(LeaveRecord.employee_id == employee_id,
        LeaveRecord.status.in_(('confirmed', 'cancelled')))
    wanted = _type_ids(leave_type_id)
    if wanted is not None:
        query = query.where(LeaveRecord.leave_type_id.in_(wanted))
    records = db.scalars(query.order_by(LeaveRecord.id)).all()
    if not records:
        return set()
    rows = {}
    for row in db.scalars(select(LeaveBalanceTransaction).where(
            LeaveBalanceTransaction.employee_id == employee_id,
            LeaveBalanceTransaction.leave_record_id.in_([record.id for record in records]),
            LeaveBalanceTransaction.transaction_type.in_(LEAVE_REQUEST_TYPES))).all():
        rows.setdefault(row.leave_record_id, []).append(row)
    proven = set()
    for record in records:
        owned = rows.get(record.id) or []
        if not owned:
            continue
        if any(row.leave_type_id != record.leave_type_id for row in owned):
            continue
        charged = as_fraction(record.charged_days)
        if charged <= 0:
            continue
        used = Fraction(0)
        reversed_ = Fraction(0)
        for row in owned:
            # Ledger days are exact but may arrive as Decimal; Fraction() keeps the sum exact.
            if row.transaction_type == 'leave_use':
                used += Fraction(ledger_amount(row))
            else:
                reversed_ += Fraction(ledger_amount(row))
        if record.status == 'confirmed':
            if -used == charged and not reversed_:
                proven.update(row.id for row in owned)
        elif record.status == 'cancelled':
            if -used == charged and reversed_ == charged:
                proven.update(row.id for row in owned)
    return proven


def proven_ledger_ids(db, employee_id, leave_type_id=None):
    """Every ledger id this employee's own verified receipts prove, of every source type.

    Callers that only need "may this row stand for source?" use this. A caller that must also
    refuse on a changed receipt keeps calling the individual verifier, which raises instead of
    skipping. Opening receipts are not included: their proof needs the reviewed selection
    identity of the caller, so those sites keep asking verified_receipt_ledger_ids directly.
    """
    from app.leave_carry_expiry import verify_expiry_receipt
    from app.leave_exact_adjustment import verified_exact_adjustment_ledger_ids
    from app.leave_month_correction import verified_correction_ledger_ids
    from app.leave_month_earning import _verify_receipt, verified_annual_release_ledger_ids
    from app.leave_zero_decision import verified_zero_ledger_ids
    from app.models import LeaveCarryExpiry, LeaveMonthEarning

    proven = set()
    for receipt in db.scalars(select(LeaveMonthEarning).where(
            LeaveMonthEarning.employee_id == employee_id)).all():
        proven.update(item['id'] for item in _verify_receipt(db, receipt)['ledger'])
    proven.update(verified_correction_ledger_ids(db, employee_id))
    proven.update(verified_annual_release_ledger_ids(db, employee_id))
    proven.update(verified_zero_ledger_ids(db, employee_id))
    # Every row a verified cash-out receipt owns: its debit, and the credit that returns it when it was cancelled.
    from app.leave_cash_out import cash_receipt_ledger_ids
    proven.update(cash_receipt_ledger_ids(db, employee_id=employee_id))
    for expiry in db.scalars(select(LeaveCarryExpiry).where(
            LeaveCarryExpiry.employee_id == employee_id)).all():
        verify_expiry_receipt(db, expiry)
        proven.add(expiry.ledger_id)
    if leave_type_id is not None:
        proven.update(verified_exact_adjustment_ledger_ids(db, employee_id, leave_type_id))
    proven.update(verified_leave_request_ledger_ids(db, employee_id, leave_type_id))
    return proven

"""Business rules for administrator-managed leave records and balance history.

Rule 2 (Mo, 5 Dec 2026 01:14:23 and 01:20:26): a leave draft cannot start before the later of the hire
date and the start of the current leave year. The leave year stays the calendar year for everyone (1 January), and the
policy editor states that plainly instead of converting a hire-anniversary choice silently. The floor reuses the
existing "dates" refusal code and its approved message; no new sentence is introduced. Historical leave that predates
the current leave year belongs to the opening balances and the legacy import, not to this draft screen.
"""
import json
from decimal import ROUND_HALF_UP, Decimal
from datetime import date, timedelta


from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.leave_balance_rules import preview_manual_balance, validate_manual_balance_change
from app.open_month import today_cairo
from app.models import (
    AuditLog,
    Employee,
    LeaveBalanceTransaction,
    LeaveRecord,
    LeaveType,
    utcnow,
)


class LeaveDraftError(ValueError):
    """Stable rejection code shared by HTTP and future master-side command wrappers."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def leave_draft_year(today: date | None = None) -> int:
    """The only year a leave draft may fall in: the current one.

    Mo, 5 Dec 2026: 2026 is the trial year on real data and 2027 is the start of live operation, so no
    balance draft opens for a year that has not started yet."""
    return (today if today is not None else today_cairo()).year


def leave_draft_floor(hire_date: date, *, today: date | None = None) -> date:
    """The earliest start date a leave draft may take: the later of the hire date and the current leave year's start."""
    return max(hire_date, date((today if today is not None else today_cairo()).year, 1, 1))


def same_days_in_month(start: date, end: date, month: date) -> tuple[date, date]:
    """The same days of the month, moved into `month`; a day that month does not have is cut to its last day.

    The length never changes: a three-day leave stays three days. A day the target month does not have (the 31st in a
    30-day month, the 29th or 30th in February) moves back far enough to keep the whole leave inside that month
    (16 Dec 2026).
    """
    from calendar import monthrange

    length = (end - start).days
    last_day = monthrange(month.year, month.month)[1]
    day = min(start.day, last_day)
    if day + length > last_day:
        day = max(1, last_day - length)
    moved_start = date(month.year, month.month, day)
    return moved_start, moved_start + timedelta(days=length)


def create_leave_draft(
    db: Session, *, employee_id: int, leave_type_id: int,
    start_date: date, end_date: date, charged_days: Decimal,
    reason: str, actor: str, audit_action: str = "leave_record_created",
) -> LeaveRecord:
    """Record administrator-managed leave, not an employee leave request.

    Caller owns transaction/permission and chooses its established audit action.
    No notice clock, confirmation, balance entry or commit occurs here.
    """
    if not charged_days.is_finite() or end_date < start_date or charged_days <= 0 or not reason.strip():
        raise LeaveDraftError("dates")
    calendar_days = (end_date - start_date).days + 1
    if charged_days > Decimal(calendar_days):
        raise LeaveDraftError("days")
    # Reserve DML table intents before the employee row, in the same global
    # alphabetical order as the AI gateway. Otherwise gateway table locks can
    # wait for this row while this transaction waits to insert its audit/leave.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("LOCK TABLE audit_logs, employees, leave_records IN ROW EXCLUSIVE MODE"))
    # FOR NO KEY UPDATE serializes creates without blocking unrelated FK KEY SHARE checks.
    employee = db.scalar(select(Employee).where(Employee.id == employee_id).with_for_update(key_share=True))
    leave_type = db.get(LeaveType, leave_type_id)
    if employee is None or employee.status != "active" or leave_type is None or not leave_type.active:
        raise LeaveDraftError("employee")
    if employee is not None and start_date < leave_draft_floor(employee.hire_date):
        raise LeaveDraftError("dates")
    draft_year = leave_draft_year()
    # A leave request may end in the coming year. A hotel cannot refuse 29 December to 3 January: HR would file two
    # invented requests instead of the real one, and the ledger could not say which year the days came from
    # (9 Dec 2026). The start still has to sit inside the draft year, and a request lying wholly in the coming
    # year is refused because that year is not open yet.
    if start_date.year != draft_year or end_date.year not in (draft_year, draft_year + 1):
        raise LeaveDraftError("year")
    overlap = db.scalar(select(LeaveRecord.id).where(
        LeaveRecord.employee_id == employee_id,
        LeaveRecord.status != "cancelled",
        LeaveRecord.start_date <= end_date,
        LeaveRecord.end_date >= start_date,
    ).limit(1))
    if overlap is not None:
        raise LeaveDraftError("overlap")
    # Which month this entry belongs to. A month past its cutoff (the whole 5th of the next month) or one whose payroll
    # run is approved or closed is not open: the entry moves into the open month and carries the month it was really
    # about, the way advances and staff actions already place theirs. Mo's rule of 27 Nov 2026: such an entry is never
    # refused or lost. The dates move with it, because the payroll month is read from them - a record left in a closed
    # month would never be counted by any run.
    from app.open_month import place_month
    target_month, retroactive_for_month = place_month(db, start_date)
    clash = None
    crossed_month = False
    if retroactive_for_month is not None:
        crossed_month = (start_date.month, start_date.year) != (end_date.month, end_date.year)
        original_start, original_end = start_date, end_date
        moved_start, moved_end = same_days_in_month(start_date, end_date, target_month)
        if (moved_start, moved_end) != (start_date, end_date):
            clash = db.scalar(select(LeaveRecord.id).where(
                LeaveRecord.employee_id == employee_id,
                LeaveRecord.status != "cancelled",
                LeaveRecord.start_date <= moved_end,
                LeaveRecord.end_date >= moved_start,
            ).limit(1))
            if clash is None:
                start_date, end_date = moved_start, moved_end
            # A collision does not slide the record and does not refuse it: it stays where it was, with its own dates,
            # and the screen shows it as a conflict to review (16 Dec 2026).
    record = LeaveRecord(
        employee_id=employee_id, leave_type_id=leave_type_id,
        start_date=start_date, end_date=end_date, calendar_days=calendar_days,
        charged_days=charged_days, reason=reason.strip(), status="draft", created_by=actor,
        retroactive_for_month=retroactive_for_month,
    )
    db.add(record)
    db.flush()
    db.add(AuditLog(actor=actor, action=audit_action, entity_type="leave_record",
                    entity_id=str(record.id),
                    new_value=f"{start_date.isoformat()}|{end_date.isoformat()}|{charged_days}",
                    reason=reason.strip()))
    if clash is not None:
        db.add(AuditLog(actor=actor, action="leave_retroactive_dates_conflict", entity_type="leave_record",
                        entity_id=str(record.id),
                        reason=(f"The entry for {retroactive_for_month.strftime('%m/%Y')} would move to "
                                f"{moved_start.strftime('%d/%m/%Y')} - {moved_end.strftime('%d/%m/%Y')} and overlaps "
                                f"leave record {clash}; it stays on its own dates and needs review.")))
    if crossed_month and retroactive_for_month is not None and clash is None:
        # The leave ran across a month boundary and now sits inside one month as a block of the same length, so the
        # days it charges are not the days it was about. Kept, not refused, and said out loud for review
        # (16 Dec 2026, known limit recorded in docs/OPEN_ITEMS.md).
        db.add(AuditLog(actor=actor, action="leave_retroactive_cross_month_review", entity_type="leave_record",
                        entity_id=str(record.id),
                        reason=(f"The leave ran from {original_start.strftime('%d/%m/%Y')} to "
                                f"{original_end.strftime('%d/%m/%Y')} across a month boundary and now sits on "
                                f"{start_date.strftime('%d/%m/%Y')} - {end_date.strftime('%d/%m/%Y')} with the same "
                                f"length; the days it charges changed and need review.")))
    return record


def leave_balance(db: Session, employee_id: int, leave_type_id: int):
    from app.leave_ledger_read import ledger_balance
    return ledger_balance(db, employee_id, leave_type_id)


def add_balance_entry(
    db: Session,
    *,
    employee_id: int,
    leave_type: LeaveType,
    transaction_type: str,
    days_delta: Decimal,
    reason: str,
    actor: str,
    leave_record_id: int | None = None,
    earning_year: int | None = None,
) -> LeaveBalanceTransaction:
    if not leave_type.tracks_balance:
        raise ValueError("This leave type does not use a balance.")
    if not reason or not reason.strip():
        raise ValueError("A reason is required for every balance transaction.")
    if not isinstance(days_delta, Decimal) or not days_delta.is_finite():
        raise ValueError("Finite Decimal days are required.")
    if days_delta == 0:
        raise ValueError("The balance change must be greater than zero or less than zero.")
    if not isinstance(transaction_type, str):
        raise ValueError("Explicit transaction type required.")
    if transaction_type in {"opening", "adjustment"}:
        validate_manual_balance_change(transaction_type, days_delta)
    elif transaction_type not in {"leave_use", "leave_reversal"}:
        raise ValueError("Unknown leave balance transaction type.")
    if transaction_type == "opening":
        # Same table order as the confirmed opening apply kernel. The ledger
        # lock also serializes legacy opening writers, including zero-category
        # receipts that deliberately have no nonzero ledger row.
        if db.get_bind().dialect.name == "postgresql":
            db.execute(text('LOCK TABLE audit_logs, employees IN ROW EXCLUSIVE MODE'))
            db.execute(text('LOCK TABLE leave_balance_transactions IN SHARE ROW EXCLUSIVE MODE'))
        receipts = db.scalars(select(AuditLog.new_value).where(
            AuditLog.action == 'leave_opening_applied',
            AuditLog.entity_type == 'leave_opening_selection'))
        for raw in receipts:
            try:
                receipt = json.loads(raw)
                if not isinstance(receipt, dict) or not isinstance(receipt.get('type_ids'), dict) or type(receipt.get('employee_id')) is not int:
                    raise ValueError('Malformed opening receipt evidence.')
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError('Malformed opening receipt evidence.') from exc
            if (receipt['employee_id'] == employee_id
                    and leave_type.id in receipt['type_ids'].values()):
                raise ValueError("An opening balance was already recorded; use an adjustment instead.")
        exists = db.scalar(
            select(LeaveBalanceTransaction.id).where(
                LeaveBalanceTransaction.employee_id == employee_id,
                LeaveBalanceTransaction.leave_type_id == leave_type.id,
                LeaveBalanceTransaction.transaction_type == "opening",
            ).limit(1)
        )
        if exists is not None:
            raise ValueError("An opening balance was already recorded; use an adjustment instead.")
    previous = leave_balance(db, employee_id, leave_type.id)
    if transaction_type in {"opening", "adjustment"}:
        # Same exact-result/resource check as AI preview, before any ledger/audit mutation.
        preview_manual_balance(previous, transaction_type, days_delta)
    entry = LeaveBalanceTransaction(
        employee_id=employee_id,
        leave_type_id=leave_type.id,
        leave_record_id=leave_record_id,
        transaction_type=transaction_type,
        days_delta=days_delta,
        earning_year=earning_year,
        reason=reason.strip(),
        created_by=actor,
    )
    db.add(entry)
    db.flush()
    current = leave_balance(db, employee_id, leave_type.id)
    db.add(AuditLog(
        actor=actor,
        action=f"leave_balance_{transaction_type}",
        entity_type="employee_leave_balance",
        entity_id=f"{employee_id}:{leave_type.id}",
        old_value=str(previous),
        new_value=str(current),
        reason=reason.strip(),
    ))
    return entry


def leave_days_by_earning_year(record) -> list[tuple[int, Decimal]]:
    """The charged days of a request, split by the earning year each calendar day falls in.

    A request from 29 December to 3 January spends days out of two earning years, and the year close reads the ledger
    by year. One row with no year left both closes unable to say what they had given away (9 Dec 2026). The split
    follows the calendar days in each year, and the last year takes the remainder so the parts always add up to the
    charged days: a split never invents or loses a day.
    """
    charged = Decimal(record.charged_days)
    start, end = record.start_date, record.end_date
    total_days = (end - start).days + 1
    calendar_parts: list[tuple[int, int]] = []
    year = start.year
    while True:
        first = max(start, date(year, 1, 1))
        last = min(end, date(year, 12, 31))
        calendar_parts.append((year, (last - first).days + 1))
        if last >= end:
            break
        year += 1
    parts: list[tuple[int, Decimal]] = []
    left = charged
    for position, (part_year, days) in enumerate(calendar_parts):
        if position == len(calendar_parts) - 1:
            share = left
        else:
            share = (charged * days / total_days).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            left -= share
        if share != 0:
            parts.append((part_year, share))
    return parts


def _post_leave_days_by_earning_year(db: Session, *, record, leave_type: LeaveType, transaction_type: str,
                                     sign: int, reason: str, actor: str) -> None:
    """Write the leave usage, or its reversal, one row per earning year."""
    for year, days in leave_days_by_earning_year(record):
        add_balance_entry(
            db,
            employee_id=record.employee_id,
            leave_type=leave_type,
            transaction_type=transaction_type,
            days_delta=days if sign > 0 else days.copy_negate(),
            reason=f"{reason} (earning year {year})",
            actor=actor,
            leave_record_id=record.id,
            earning_year=year,
        )


class OverdraftApprovalRequired(ValueError):
    """A new deduction is larger than the days the employee has: HR has to approve it explicitly.

    Carries the two numbers so the screen can name them without re-reading the ledger. A negative balance produced by
    reversing or adjusting days that are already recorded is a different case and never asks for approval (9 Dec 2026).
    """

    def __init__(self, available, needed):
        # Kept exactly as read: the ledger returns Decimal or Fraction and converting would lose the exact amount.
        self.available = available
        self.needed = needed
        super().__init__(f"overdraft_approval_required: needed {_exact_text(needed)}, available {_exact_text(available)}")


def _exact_text(value) -> str:
    """The exact amount as text, for an audit value or a message. Never a rounded float."""
    from fractions import Fraction
    if isinstance(value, Decimal):
        return format(value, "f")
    exact = Fraction(value)
    return str(exact.numerator) if exact.denominator == 1 else f"{exact.numerator}/{exact.denominator}"


def confirm_leave(db: Session, record: LeaveRecord, actor: str, *, identity: dict,
                  overdraft_approval: dict | None = None) -> None:
    if record.status != "draft":
        raise ValueError("Only a draft leave record can be confirmed.")
    leave_type = db.get(LeaveType, record.leave_type_id)
    if leave_type is None or not leave_type.active:
        raise ValueError("The selected leave type is not active.")
    if leave_type.tracks_balance:
        # Mo, 5 Dec 2026 00:51 (option 1): a leave confirmed in a new year cannot consume days the previous
        # year's close has not accounted for, so the checkpoint must exist before the usage is written. Same transaction.
        from app.leave_year_transition import require_transition_before_money
        try:
            require_transition_before_money(db, employee_id=record.employee_id,
                                            month_start=record.start_date.replace(day=1), identity=identity)
        except ValueError as refusal:
            # The year-transition module's own sentence is written for the money paths that read a balance
            # ("...before next-year earning"). Reaching confirm_leave it told an employee confirming a January leave
            # about a checkpoint and next-year earnings, which is not the step in front of them (review, 11 Dec 2026).
            # The condition is untouched; only the sentence the confirmer reads.
            if str(refusal) != 'Reviewed year-transition checkpoint required before next-year earning.':
                raise
            raise ValueError(
                'قبل تأكيد إجازة في سنة جديدة، لازم إقفال مُراجَع للسنة السابقة. راجع إقفال السنة من شاشة الإجازات وبعدين أكّد الطلب.'
            ) from refusal
        # A new deduction above the days available is HR's decision, not a silent negative balance. The check lives here,
        # in the service, so every entry point obeys it; the screen only asks the question (9 Dec 2026).
        needed = Decimal(record.charged_days)
        available = leave_balance(db, record.employee_id, leave_type.id)
        if needed > available:
            if overdraft_approval is None:
                raise OverdraftApprovalRequired(available, needed)
            reason = str(overdraft_approval.get("reason") or "").strip()
            if not reason:
                raise ValueError("A reason is required to approve a deduction above the available balance.")
            approved_by = str(overdraft_approval.get("approved_by") or actor)
            db.add(AuditLog(
                actor=approved_by,
                action="leave_overdraft_approved",
                entity_type="leave_record",
                entity_id=str(record.id),
                old_value=f"available={_exact_text(available)}|deducted={_exact_text(needed)}",
                new_value=f"balance_after={_exact_text(__import__('fractions').Fraction(available) - __import__('fractions').Fraction(needed))}",
                reason=reason,
            ))
            db.flush()
        _post_leave_days_by_earning_year(db, record=record, leave_type=leave_type, transaction_type="leave_use",
                                         sign=-1, reason=f"Confirmed leave record #{record.id}", actor=actor)
    record.status = "confirmed"
    record.confirmed_by = actor
    record.confirmed_at = utcnow()
    db.add(AuditLog(
        actor=actor,
        action="leave_confirmed",
        entity_type="leave_record",
        entity_id=str(record.id),
        old_value="draft",
        new_value="confirmed",
        reason=record.reason,
    ))


def cancel_leave(db: Session, record: LeaveRecord, actor: str, reason: str) -> None:
    if record.status == "cancelled":
        raise ValueError("This leave record is already cancelled.")
    if record.status == "confirmed":
        leave_type = db.get(LeaveType, record.leave_type_id)
        if leave_type and leave_type.tracks_balance:
            # Reverse what was actually posted, not what the record would post today. Recomputing the split uses the
            # record's current dates, so a record whose dates changed between confirmation and cancellation would
            # reverse a different split and leave part of the original in the ledger (review, 9 Dec 2026).
            posted = db.scalars(select(LeaveBalanceTransaction).where(
                LeaveBalanceTransaction.leave_record_id == record.id,
                LeaveBalanceTransaction.transaction_type == "leave_use",
            ).order_by(LeaveBalanceTransaction.id)).all()
            if posted:
                for row in posted:
                    add_balance_entry(
                        db,
                        employee_id=record.employee_id,
                        leave_type=leave_type,
                        transaction_type="leave_reversal",
                        days_delta=Decimal(row.days_delta).copy_negate(),
                        reason=f"Cancellation of leave record #{record.id}: {reason.strip()}",
                        actor=actor,
                        leave_record_id=record.id,
                        earning_year=row.earning_year,
                    )
            else:
                _post_leave_days_by_earning_year(db, record=record, leave_type=leave_type,
                                                 transaction_type="leave_reversal", sign=1,
                                                 reason=f"Cancellation of leave record #{record.id}: "
                                                        f"{reason.strip()}", actor=actor)
    old_status = record.status
    record.status = "cancelled"
    record.cancelled_by = actor
    record.cancelled_at = utcnow()
    record.cancellation_reason = reason.strip()
    db.add(AuditLog(
        actor=actor,
        action="leave_cancelled",
        entity_type="leave_record",
        entity_id=str(record.id),
        old_value=old_status,
        new_value="cancelled",
        reason=reason.strip(),
    ))

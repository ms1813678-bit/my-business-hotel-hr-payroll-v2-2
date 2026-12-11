"""Termination annual-leave decision: information plus one audit record.

Mo (23:25-23:28): at the end-of-service settlement HR records how many annual
days he decided. The days come from the employee's remaining annual balance
through the LAST WORK DAY, by the established leave rules, never above it.

The balance is read from the existing termination evidence read, which runs the
monthly projection kernel (opening carry plus entitlement through the end date,
minus registered usage) with accrual clipped at the recorded service end. No new
arithmetic rule is added here. The current ledger balance is shown as an
information row only and never sets the cap.

The release is evaluated as of the day AFTER the final work day (end + 1), so the cap cannot
change after the fact because the calendar moved. End + 1 and not end itself: the last work day
is worked in full, so a first full month ending on that day counts as finished (hire 25 Nov,
end 31 Dec: release date is 1 Jan, and evaluating on 31 Dec would wrongly hold the credit back).
This day-after choice is a writer default. The termination evidence page
evaluates release as of today; for a past end date the two can differ (writer default).

This module moves nothing: no ledger row, no payroll line, no clearance form.
The only write is one append-only audit row. The clearance dues screens
(item 9) are not built; the audit row is the hand-off point, and nothing feeds
dues today.

Before six months (Mo, 29 Nov 00:13; counted hire day and last day both, all
employees): the leave entitlement is CANCELLED, so the cap is zero and no positive decided days
are possible, and the annual leave already taken (register A days from hire to the last work day)
is DEDUCTED from clearance dues. Owner decision (Mo, 29 Nov 00:37:38 and 00:39:02, verified in his messages): only basic
salary enters ALL dues calculations and ALL deductions; bonuses of any type are excluded. The
deduction is valued as taken days x basic salary / 30 on the chosen payroll item
(calculate_leave_cash, which takes the basic salary only). The deduction amount appears in the evidence screen and the audit row only; the
dues screens (item 9) do not exist, so nothing consumes it and nothing is posted.

The amount is information only and uses calculate_leave_cash (basic salary only)
(divided by 30, rounded once).
"""
import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import func, or_, select

from app.leave_cash_math import calculate_leave_cash
from app.leave_cash_out import _verify_cash_receipt, parse_cash_days
from app.leave_exact_amount import as_fraction, canonical_amount, display_days
from app.leave_termination_evidence import read_termination_evidence
from app.models import (AuditLog, Employee, EmployeeServicePeriod, LeaveBalanceTransaction, LeaveMonthEarning,
    LeaveOpeningSelection, LeaveCashOut, LeaveRecord, LeaveType, PayrollItem, PayrollRun)

# Mo's answer to the open question applies here, in ONE line:
#   1 = release evaluated the day after the last work day (end + 1, writer default shipped for review)
#   0 = release evaluated on the last work day itself.
RELEASE_DAYS_AFTER_END = 1

ACTION = 'leave_termination_annual_decision'
DEDUCTION_VALUATION = 'owner decision 29 Nov: taken days x basic salary only / 30, bonuses excluded from all dues and deductions'
INFORMATION_VALUATION = 'owner decision 29 Nov: decided days x basic salary only / 30, bonuses excluded from all dues and deductions'
ENTITY = 'leave_termination_decision'
MODES = ('none', 'all', 'days')


def entity_key(employee_id, end):
    """One decision stream per employee AND final service end, so a rehire starts clean."""
    return f'{employee_id}:{end.isoformat()}'

# Evidence gaps that make the through-date balance unreliable. A positive decision
# is refused while any is present; "none" can still be recorded.
BLOCKING_ISSUES = {
    'annual_use_history_incomplete_not_zero': 'أيام غير معروفة في السجل — الاستخدام غير مكتمل وليس صفرا',
    'original_hire_and_first_service_start_disagree': 'تاريخ التعيين الأصلي وبداية أول فترة خدمة غير متطابقين',
    'multiple_service_periods_rehire_scope_unresolved': 'فترات خدمة متعددة (إعادة تعيين) — نطاق احتساب الاستخدام غير محسوم (س2)',
    'linked_legacy_leave_evidence_unresolved_no_register_inference': 'أدلة إجازات مرتبطة غير محسومة — لا استنتاج من السجل',
    'six_month_boundary_incomplete_dates': 'حد الستة أشهر غير مكتمل — تاريخ التعيين أو نهاية العمل غير متاح',
}
# Issues on the annual reconciliation row that make the balance unreliable.
# Writer default (not a Mo decision): 'selected_opening_is_not_released_credit' and
# 'ledger_overlap_not_reconciled' are on EVERY row by design (the opening is a selected source,
# not a released credit, and the ledger is shown separately), so they stay information only;
# the release reason is also information (it is why released is below earned).
BLOCKING_ROW_ISSUES = {
    'category_inactive': 'نوع الإجازة السنوية غير مفعل',
    'category_not_balance_tracked': 'نوع الإجازة السنوية لا يتتبع الرصيد',
    'exact_ledger_category_unresolved': 'فئة السجل الدقيقة للإجازة السنوية غير محسومة',
}


def employee_of_selection(db, selection_id):
    opening = db.get(LeaveOpeningSelection, selection_id, populate_existing=True)
    if opening is None:
        raise ValueError('Confirmed source selection required.')
    employee = db.get(Employee, opening.employee_id, populate_existing=True)
    if employee is None:
        raise ValueError('Recorded employee required.')
    return employee


def through_date_information(db, *, selection_id, employee, end, identity, writing=False):
    """Balance through the final work day from the existing projection kernel.

    Returns the evidence, the cap (never negative, None when blocked) and the
    information rows. Raises ValueError when the end is not the recorded final
    service end.
    """
    monthly = db.scalars(select(LeaveMonthEarning).where(
        LeaveMonthEarning.employee_id == employee.id,
        LeaveMonthEarning.selection_id == selection_id,
        ).order_by(LeaveMonthEarning.month_start.desc()).limit(1)).first()
    if monthly is None:
        raise ValueError('Recorded monthly earning evidence required.')
    saved = json.loads(monthly.source_json)
    insurance = {(i, date.fromisoformat(m)): Decimal(v) if v is not None else None
        for i, m, v in saved['current_insurance_years']}
    age_dates = {date.fromisoformat(m): date.fromisoformat(d)
        for m, d in saved['age_evaluation_dates']}
    release_on = end + timedelta(days=RELEASE_DAYS_AFTER_END)
    evidence = read_termination_evidence(db, selection_id=selection_id,
        department_id=employee.department_id, end_work_date=end,
        current_insurance_years=insurance, age_evaluation_dates=age_dates,
        release_evaluated_on=release_on, writing=writing, **identity)
    cashed, unverified = cashout_status(db, employee.id, end)
    return info_from_evidence(evidence, ledger_entries_after(db, employee.id, end), release_on,
        cashout_days=cashed, cashout_unverified=unverified, expired_days=expired_days(db, employee.id, end))


def verified_cashout_days(db, employee_id, end=None):
    return cashout_status(db, employee_id, end)[0]


def service_period_bounds(db, employee_id, end):
    """(start, next_start) of the service period that ends on the final work day: a cash-out dated
    before that start belongs to an earlier period, one dated from the next period's start to a later one."""
    periods = db.scalars(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee_id).order_by(EmployeeServicePeriod.start_date)).all()
    current = next((p for p in periods if p.end_date == end), None)
    if current is None:
        raise ValueError('Service period of the final work day required.')
    later = [p.start_date for p in periods if p.start_date > current.start_date]
    return current.start_date, (min(later) if later else None)


def opening_basis_date(db, employee_id):
    """Effective start of the employee's confirmed manual opening, or None when there is none.

    Everything before that date is already reflected in the opening balance, so a cash-out receipt dated
    before it must not be subtracted a second time (H9).
    """
    from app.models import LeaveHistoricalEvidencePreparation, LeaveManualOpeningGroup, LeaveOpeningSelection
    from app.leave_manual_opening import review_manual_opening
    group_id = db.scalar(select(LeaveOpeningSelection.group_id)
        .where(LeaveOpeningSelection.employee_id == employee_id)
        .order_by(LeaveOpeningSelection.created_at.desc()).limit(1))
    if group_id is None:
        return None
    group = db.get(LeaveManualOpeningGroup, group_id)
    if group is None:
        return None
    row = db.get(LeaveHistoricalEvidencePreparation, group.annual_id)
    if row is None:
        return None
    return date.fromisoformat(review_manual_opening(row)['effective_start'])


def expired_days(db, employee_id, end=None):
    """Annual days removed by posted carry-expiry receipts: verified receipts only, never a guess (H10).

    With `end`, only receipts dated inside that service period count, the same bound cashout_status uses: a
    rehired employee's earlier period must not eat into the new period's cap. The receipt's date is the one its
    ledger row carries, which verify_expiry_receipt checks against the receipt's own evaluated_on.
    """
    from app.leave_carry_expiry import verify_expiry_receipt
    from app.models import LeaveBalanceTransaction, LeaveCarryExpiry
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    if annual is None:
        return Fraction(0)
    bounds = service_period_bounds(db, employee_id, end) if end is not None else (None, None)
    total = Fraction(0)
    for row in db.scalars(select(LeaveCarryExpiry).where(
            LeaveCarryExpiry.employee_id == employee_id,
            LeaveCarryExpiry.leave_type_id == annual.id)).all():
        verify_expiry_receipt(db, row)
        expired_on = db.get(LeaveBalanceTransaction, row.ledger_id).released_on
        if bounds[0] is not None and expired_on < bounds[0]:
            continue
        if bounds[1] is not None and expired_on >= bounds[1]:
            continue
        total += abs(Fraction(row.excluded_canonical))
    return total


def cashout_status(db, employee_id, end=None):
    """(verified days, number of receipts that failed verification and were NOT counted).
    With `end`, only receipts dated inside that service period count, so a rehire starts clean."""
    # Annual days already cashed out: sum of the days of this employee's annual cash-out receipts whose
    # ledger debit (key leave_cashout:) verifies. A receipt that fails verification is not counted.
    bounds = service_period_bounds(db, employee_id, end) if end is not None else (None, None)
    # A receipt dated before the opening basis is already inside that opening balance, so subtracting it again
    # would understate the cap (H9).
    basis = opening_basis_date(db, employee_id)
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    if annual is None:
        return Fraction(0), 0
    total = Fraction(0)
    failed = 0
    # A reversed cash-out returns its days, so it must not eat the termination cap either. The counter credit puts the
    # days back in the ledger; this keeps them out of the "already cashed out" total as well (10 Dec 2026).
    for row in db.scalars(select(LeaveCashOut).where(LeaveCashOut.employee_id == employee_id,
            LeaveCashOut.leave_type_id == annual.id, LeaveCashOut.cancelled_at.is_(None))).all():
        if bounds[0] is not None and row.evaluated_on < bounds[0]:
            continue
        if bounds[1] is not None and row.evaluated_on >= bounds[1]:
            continue
        if basis is not None and row.evaluated_on < basis:
            continue
        try:
            _verify_cash_receipt(db, row)
        except ValueError:
            failed += 1
            continue
        total += Fraction(row.days_canonical)
    return total, failed


def info_from_evidence(evidence, later_entries, release_on, cashout_days=Fraction(0), cashout_unverified=0,
                       expired_days=Fraction(0)):
    """Pure: turns one evidence read into the cap and the information rows."""
    row = next((r for r in evidence.reconciliation.rows if r.code == 'A'), None)
    if row is None:
        raise ValueError('Annual projection row required.')
    through = as_fraction(row.released_scenario_balance)
    earned = as_fraction(row.earned_scenario_balance)
    ledger = None if row.ledger_total_separate is None else as_fraction(row.ledger_total_separate)
    blockers = [text for key, text in BLOCKING_ISSUES.items() if key in evidence.issues]
    blockers += [text for key, text in BLOCKING_ROW_ISSUES.items() if key in row.issues]
    short = evidence.under_six_months
    cancelled = short is True
    cashout = as_fraction(cashout_days)
    expired = as_fraction(expired_days)
    # Posted carry-expiry receipts removed those days from the balance, so they are not payable here (H10).
    cap = Fraction(0) if cancelled else cap_of(through - cashout - expired, bool(blockers))
    taken = evidence.annual_taken_since_hire
    deduction_days = Fraction(taken) if cancelled and taken is not None else None
    return dict(short=short, entitlement_cancelled=cancelled, deduction_days=deduction_days,
        deduction_days_text='—' if deduction_days is None else display_days(deduction_days),
        evidence=evidence, through=through, earned=earned, ledger=ledger,
        cap=cap, cashout_days=cashout, cashout_unverified=cashout_unverified, blockers=blockers, later_entries=later_entries, release_on=release_on.isoformat(),
        texts=dict(through=display_days(through), earned=display_days(earned),
            ledger='—' if ledger is None else display_days(ledger),
            cap=display_days(cap), cashout=display_days(cashout)))


def cap_of(released_balance, blocked):
    """The cap is the released-scenario balance through the final work day, never negative,
    and zero while evidence gaps exist. Earned and ledger balances never set it."""
    if blocked:
        return Fraction(0)
    return max(as_fraction(released_balance), Fraction(0))


def ledger_entries_after(db, employee_id, end):
    """Annual ledger entries whose release date or leave start is after the final work day.

    Information only: a release or leave date after the end is not proof of use after
    termination, and it never replaces the through-date balance.
    """
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    if annual is None:
        return 0
    return int(db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)
        .outerjoin(LeaveRecord, LeaveRecord.id == LeaveBalanceTransaction.leave_record_id)
        .where(LeaveBalanceTransaction.employee_id == employee_id,
               LeaveBalanceTransaction.leave_type_id == annual.id,
               or_(LeaveRecord.start_date > end, LeaveBalanceTransaction.released_on > end))) or 0)


def decide_days(mode, days_text, cap):
    """Exact decided days. None = 0. All = the cap. N = typed, never above the cap."""
    cap = as_fraction(cap)
    if cap < 0:
        cap = Fraction(0)
    if mode == 'none':
        return Fraction(0)
    if mode == 'all':
        return cap
    if mode == 'days':
        days = parse_cash_days(days_text)
        if days <= 0:
            raise ValueError('Positive decided days required.')
        if days > cap:
            raise ValueError('Decided days cannot exceed the remaining annual balance through the last work day.')
        return days
    raise ValueError('Decision must be none, all or days.')


def payroll_choices(db, employee_id):
    return db.execute(select(PayrollItem, PayrollRun)
        .join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id)
        .where(PayrollItem.employee_id == employee_id)
        .order_by(PayrollRun.period_start.desc()).limit(24)).all()


def basis_for(db, employee, payroll_item_id):
    """Basic and performance bonus of one explicitly chosen payroll item of this employee.

    Any run status is accepted (information only). The item must belong to the
    employee and carry the same code snapshot.
    """
    if payroll_item_id is None:
        return None
    item = db.get(PayrollItem, payroll_item_id, populate_existing=True)
    if item is None or item.employee_id != employee.id or item.employee_code_snapshot != employee.code:
        raise ValueError('Selected payroll item does not belong to this employee.')
    for amount in (item.salary_basis, item.performance_bonus):
        if not isinstance(amount, Decimal) or not amount.is_finite() or amount < 0:
            raise ValueError('Payroll basis amounts must be finite nonnegative Decimals.')
    return item


def basis_snapshot(db, item):
    """Period, run status and amounts of the chosen item, shown and recorded with the decision."""
    if item is None:
        return None
    run = db.get(PayrollRun, item.payroll_run_id, populate_existing=True)
    if run is None:
        raise ValueError('Selected payroll run is missing.')
    return dict(payroll_item_id=item.id, run_id=run.id, run_status=run.status,
        period_start=run.period_start.isoformat(), period_end=run.period_end.isoformat(),
        employee_code=item.employee_code_snapshot, basic_salary=format(item.salary_basis, 'f'),
        performance_bonus=format(item.performance_bonus, 'f'))


def basis_sha256(snapshot):
    """Digest of the shown payroll basis (None-safe), bound into the review token."""
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def information_amount(days, item):
    """Information only. None when no days or no chosen basis."""
    if item is None or as_fraction(days) <= 0:
        return None
    # Owner decision (29 Nov 12:39): only basic salary enters dues, no bonus of any type.
    return calculate_leave_cash(days=days, basic_salary=item.salary_basis)


def deduction_amount(info, item):
    """Information only. None unless a short-service leaver, known taken days above zero and a
    chosen payroll basis. Owner decision (Mo, 29 Nov 00:37:38 and 00:39:02, verified): basic salary only, no bonus
    of any type enters dues or deductions."""
    days = info['deduction_days']
    if item is None or days is None or days <= 0:
        return None
    return calculate_leave_cash(days=days, basic_salary=item.salary_basis)


def latest_decision(db, employee_id, end):
    row = db.scalars(select(AuditLog).where(AuditLog.action == ACTION,
        AuditLog.entity_type == ENTITY, AuditLog.entity_id == entity_key(employee_id, end))
        .order_by(AuditLog.id.desc()).limit(1)).first()
    if row is None:
        return None
    data = json.loads(row.new_value)
    data['recorded_at'] = row.created_at
    data['recorded_by'] = row.actor
    data['reason'] = row.reason
    data['display_days'] = display_days(Fraction(data['days']))
    return data


def existing_operation(db, employee_id, end, operation_id):
    """The audit payload already written for this one-time operation, or None."""
    rows = db.scalars(select(AuditLog).where(AuditLog.action == ACTION,
        AuditLog.entity_type == ENTITY, AuditLog.entity_id == entity_key(employee_id, end),
        AuditLog.new_value.like(f'%{operation_id}%'))).all()
    for row in rows:
        data = json.loads(row.new_value)
        if data.get('operation_id') == operation_id:
            return data
    return None


def record_decision(db, *, selection_id, employee, end, mode, days_text, payroll_item_id, reason,
                    actor, operation_id, previous_operation_id, reviewed_evidence_sha256, reviewed_cap,
                    identity, reviewed_basis_sha256, alerts_acknowledged_at=None):
    """Validate against the through-date balance and append ONE audit row. Posts nothing.

    Replay: the same one-time operation id returns the first record and writes nothing.
    Amendment: a new decision for the same employee and final end names the decision it
    replaces (previous_operation_id, the latest one when the screen was reviewed). If a
    different decision was saved since, the save is refused so nothing is overwritten
    unseen. The latest record wins when read; earlier rows stay as history.
    Freshness: the evidence digest and cap must still equal what was reviewed.
    """
    reason = (reason or '').strip()
    if not reason or len(reason) > 1000:
        raise ValueError('Explicit bounded reason required.')
    if len(operation_id) != 64 or any(c not in '0123456789abcdef' for c in operation_id):
        raise ValueError('One-time operation id required.')
    again = existing_operation(db, employee.id, end, operation_id)
    if again is not None:
        return again, False
    latest = latest_decision(db, employee.id, end)
    if (latest['operation_id'] if latest else None) != previous_operation_id:
        raise ValueError('Another decision was saved since this review. Reload and review again.')
    info = through_date_information(db, selection_id=selection_id, employee=employee, end=end,
        identity=identity, writing=True)  # this path saves a decision: the exclusive gate stays
    if (info['evidence'].evidence_sha256 != reviewed_evidence_sha256
            or canonical_amount(info['cap']) != reviewed_cap):
        raise ValueError('Evidence or balance changed since review. Reload and review again.')
    if info['blockers'] and mode != 'none':
        raise ValueError('Positive days are refused while the balance evidence has gaps.')
    days = decide_days(mode, days_text, info['cap'])
    item = basis_for(db, employee, payroll_item_id)
    snapshot = basis_snapshot(db, item)
    if basis_sha256(snapshot) != reviewed_basis_sha256:
        raise ValueError('Payroll basis changed since preview. Preview again.')
    calc = information_amount(days, item)
    deduction = deduction_amount(info, item)
    payload = dict(operation_id=operation_id, supersedes=previous_operation_id, mode=mode,
        days=canonical_amount(days),
        through_date_balance=canonical_amount(info['through']),
        earned_scenario_balance=canonical_amount(info['earned']),
        current_ledger_balance=None if info['ledger'] is None else canonical_amount(info['ledger']),
        end_work_date=end.isoformat(), selection_id=selection_id,
        evidence_sha256=info['evidence'].evidence_sha256, basis=snapshot,
        information_amount=format(calc.cash_egp, 'f') if calc is not None else None,
        under_six_months=info['short'], entitlement_cancelled=info['entitlement_cancelled'],
        deduction_days=None if info['deduction_days'] is None else canonical_amount(info['deduction_days']),
        deduction_amount=format(deduction.cash_egp, 'f') if deduction is not None else None,
        deduction_valuation=DEDUCTION_VALUATION,
        information_valuation=INFORMATION_VALUATION,
        posted=False, feeds_clearance_dues=False,
        # HR read the alerts on the screen before the calculation: the audit row says who and when, because the
        # screen's acknowledgment is the only record of it.
        alerts_acknowledged={"by": actor, "at": alerts_acknowledged_at})
    db.add(AuditLog(actor=actor, action=ACTION, entity_type=ENTITY, entity_id=entity_key(employee.id, end),
        old_value=previous_operation_id, new_value=json.dumps(payload, sort_keys=True), reason=reason))
    db.flush()
    return payload, True

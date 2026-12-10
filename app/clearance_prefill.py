"""Clearance prefill, read-only (item 9 dues wiring, increment 1).

Computes the CALCULATED dues for one employee and last work day from recorded sources. It writes
nothing, pays nothing and excludes nobody from payroll. Four things stay separate:
  1. calculated dues (this module);
  2. payment source: the payroll run, decided by a delegated decision of 10 Dec 2026 - the leaver's last
     month is the month's payroll run, never cash typed in the clearance sheet;
  3. recorded paid/received amounts: not recorded anywhere yet, so always None here;
  4. outstanding debt (advance larger than the dues).
A payroll item, even approved or closed, is shown as status only. It is never proof of payment.
The salary line is the month's pay less its absence and lateness, taken from the payroll item or from payroll's own functions (_net_of_deductions).
Sources: Employee.basic_salary (basic only), EmployeeServicePeriod.end_date (last work day),
the latest termination-decision audit payload (leave line), paid advances' unapplied installments
(the same rows payroll's leaver rule takes). Days worked = calendar days from the 1st (or the
service start in that month) to the last work day, both counted, over the actual days of the month,
using payroll's own helpers (_employee_snapshot_on_date, _active_day_set, _prorated_base_by_calendar_days).
Fail closed: unchecked or stale leave proof, unapplied advance installments of earlier months,
salary-history gaps and a daily-hours change in the month all give incomplete, no amount.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass, replace
from fractions import Fraction
from decimal import Decimal

from sqlalchemy import select

from app.clearance_dues import ClearanceLeaveLine, clearance_leave_line, leave_line_fresh
from app.clearance_net_dues import COMPLETE, NetDues, SalaryDueLine, net_dues, salary_due_line
from app.employee_debts import open_debt_total, settlement_can_finalize
from app.leave_termination_decision import employee_of_selection, latest_decision, through_date_information
from app.print_amounts import printed_pounds
from app.models import (AdvanceInstallment, AdvanceRequest, Employee, EmployeeServicePeriod, PayrollItem,
                        PayrollRun)
from app.payroll_workflow import (_active_day_set, _employee_snapshot_on_date, _prorated_base_by_calendar_days,
                                  deduction_line_amounts, employee_month_deductions)

SETTLED_RUN_STATUSES = ('approved', 'closed')  # warning only: the end month is already in such a run
# a delegated decision of 10 Dec 2026: the leaver's last month comes from the payroll run, not from cash in the
# clearance sheet. The field stays so a reader sees which source the figures came from.
PAYMENT_SOURCE = 'payroll_run'


@dataclass(frozen=True)
class ClearancePrefill:
    status: str                      # complete | incomplete
    reason: str
    employee_id: int
    last_work_day: object
    basic_salary: Decimal | None
    days_in_month: int | None
    days_worked: int | None
    salary: SalaryDueLine | None
    leave: ClearanceLeaveLine | None
    leave_fresh: bool | None         # None: freshness not checked by the caller
    advance_unrecovered: Decimal | None
    advance_before_month: Decimal | None  # unapplied installments of EARLIER months (payroll's leaver rule skips them)
    advance_in_month: Decimal | None
    advance_after_month: Decimal | None
    net: NetDues | None
    payroll_item_status: str | None  # status of that month's run, or None when no item exists
    payroll_item_id: int | None
    # The same dues before they were rounded to whole pounds. The debt gate acts on this, so a shortfall smaller than
    # a pound still blocks instead of disappearing behind the printed figure (reviewer 3 through Main, 8 Dec 2026).
    exact_net: NetDues | None = None
    payment_source: str = PAYMENT_SOURCE
    recorded_open_debt: Decimal = Decimal('0.00')  # EmployeeDebt rows (created when the last run closed), net of recorded payments
    settlement_finalizable: bool = False           # employee_debts.settlement_can_finalize: no open recorded debt
    paid_amount: Decimal | None = None   # no recorded dues payment exists yet (debt payments are in employee_debts)
    received_declared: bool = False      # never true from calculation alone


def _incomplete(reason, employee_id, last_work_day, **kw):
    base = dict(basic_salary=None, days_in_month=None, days_worked=None, salary=None, leave=None,
                leave_fresh=None, advance_unrecovered=None, advance_before_month=None,
                advance_in_month=None, advance_after_month=None, net=None, payroll_item_status=None,
                payroll_item_id=None)
    base.update(kw)
    return ClearancePrefill('incomplete', reason, employee_id, last_work_day, **base)


def last_service_end(db, employee_id):
    return db.scalars(select(EmployeeServicePeriod.end_date).where(
        EmployeeServicePeriod.employee_id == employee_id).order_by(
        EmployeeServicePeriod.start_date.desc()).limit(1)).first()


def advance_installments(db, employee_id):
    """(payroll_month, amount) of paid advances' installments that no run has applied and that are still due.

    Only a scheduled installment is due (Mo via Main, 9 Dec 2026 — no message id, the same rule the payroll queries
    follow): a reversed one
    means the money was given back or the installment was cancelled, and a reopened run releases its installments
    back to scheduled, so nothing genuinely owed is lost by this filter.
    """
    return db.execute(select(AdvanceInstallment.payroll_month, AdvanceInstallment.amount).join(
        AdvanceRequest, AdvanceRequest.id == AdvanceInstallment.advance_request_id).where(
        AdvanceRequest.employee_id == employee_id, AdvanceRequest.status == 'paid',
        AdvanceInstallment.status == 'scheduled',
        AdvanceInstallment.applied_payroll_run_id.is_(None))).all()


def split_advance(rows, end):
    """Split unapplied installments by their payroll month against the last work day's month.

    Payroll's leaver rule takes this month's installment (the month's run) and every LATER one, in
    the last month. It takes none from EARLIER months. So an unapplied earlier-month installment is
    reported separately and makes the prefill incomplete (no guess about who collects it).
    Returns (before, in_month, after) as Decimals."""
    first = end.replace(day=1)
    before = inside = after = Decimal('0.00')
    for month, amount in rows:
        if month < first:
            before += Decimal(amount)
        elif month == first:
            inside += Decimal(amount)
        else:
            after += Decimal(amount)
    return before, inside, after


def unrecovered_advance(db, employee_id) -> Decimal:
    """All unapplied installments regardless of month (kept for callers that want the raw total)."""
    return sum((Decimal(a) for _, a in advance_installments(db, employee_id)), Decimal('0.00'))


def _salary(db, emp, end, dim):
    """Salary due through the last work day, aligned with payroll's own month computation.

    Basic comes from the employee's history as of the month start (not the latest mirror). A basic
    change inside the month is prorated by payroll's helper; a daily-hours change inside the month
    is refused as payroll refuses it. Returns (reason, basic, days_worked, SalaryDueLine, (daily_hours, periods)).
    This is the pay for the days worked, before absence and lateness: _net_of_deductions takes those off."""
    first = end.replace(day=1)
    try:
        snap, changes = _employee_snapshot_on_date(db, emp, first)
    except ValueError:
        return 'salary_history_inconsistent', None, None, None, None
    mid = [c for c in changes if c.field_name in {'basic_salary', 'daily_hours'} and first < c.effective_date <= end.replace(day=dim)]
    if any(c.field_name == 'daily_hours' for c in mid):
        return 'daily_hours_change_in_month', None, None, None, None
    basic = Decimal(snap['basic_salary'])
    periods = db.scalars(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == emp.id, EmployeeServicePeriod.start_date <= end,
        (EmployeeServicePeriod.end_date.is_(None)) | (EmployeeServicePeriod.end_date >= first))).all()
    active = _active_day_set(periods, first, end)
    basic_changes = [c for c in mid if c.field_name == 'basic_salary']
    if basic_changes:
        amount = _prorated_base_by_calendar_days(basic, basic_changes, active, first, dim)
        return (None, basic, len(active), SalaryDueLine(COMPLETE, amount, 'basic_prorated_by_payroll_helper'),
                (Decimal(snap['daily_hours']), periods))
    return (None, basic, len(active), salary_due_line(basic_salary=basic, days_in_month=dim, days_worked=len(active)),
            (Decimal(snap['daily_hours']), periods))


def _net_of_deductions(db, emp, end, basic, salary, context, item):
    """The salary line a leaver is actually paid: the month's pay less absence and lateness (Mo, 4 Dec 2026, option 1).

    One source for the figures, never a second copy of the arithmetic:
    - a payroll item exists for the last month: its own base salary and its own absence and lateness lines, as
      payroll counts them (a line HR cancelled reads zero, a lateness figure HR typed stays as typed);
    - no item yet: payroll_workflow.employee_month_deductions, which runs the functions create_payroll_run runs.
    Bonuses, the advance and every other payroll line stay outside, as before (owner decision 29 Nov: only basic
    salary enters dues). Returns the SalaryDueLine, or an incomplete reason when the deductions exceed the pay:
    payroll carries that excess to a next month a leaver does not have, so no amount is guessed.
    """
    if item is not None:
        lines = deduction_line_amounts(item)
        pay = Decimal(item.base_salary)
        absence, lateness = lines['absence_deduction'], lines['lateness_deduction']
        reason = 'payroll_item_net_of_absence_and_lateness'
    else:
        daily_hours, periods = context
        month = employee_month_deductions(db, emp.id, salary_basis=basic, daily_hours=daily_hours, periods=periods,
                                          year=end.year, month=end.month)
        pay, absence, lateness = salary.amount, month.absence_deduction, month.lateness_deduction
        reason = 'computed_net_of_absence_and_lateness'
    # Payroll pays whole pounds and stores its net that way, so the sheet states the same figure instead of a
    # piastre amount payroll never pays (final-review choices:39 — no piastres on any printed table (6 Dec 2026 22:17–22:19)).
    amount = printed_pounds(pay - absence - lateness)
    if amount < 0:
        return None
    return replace(salary, amount=amount, reason=reason)


def printed_net_dues(salary: SalaryDueLine, leave: ClearanceLeaveLine, advance) -> NetDues:
    """The dues as the sheet states them: every line at whole pounds first, then the sum.

    Rounding each line is what lets the printed sheet's lines add up to the total it states (Mo, 6 Dec 2026 22:17-22:19, through Main). Payroll
    rounds its net once instead, so the two figures can differ by a pound or two on the same month; that difference is
    expected and neither is adjusted to match the other.
    """
    salary = replace(salary, amount=printed_pounds(salary.amount))
    if leave.signed_amount is not None:
        leave = replace(leave, signed_amount=printed_pounds(leave.signed_amount))
    return net_dues(salary, leave, printed_pounds(advance))


def prefill(db, employee_id, *, leave_fresh=None) -> ClearancePrefill:
    """leave_fresh must be True (the caller recomputed the decision evidence digest). None (unchecked)
    and False (stale) both give incomplete: an unchecked leave proof is never trusted."""
    emp = db.get(Employee, employee_id)
    if emp is None:
        return _incomplete('employee_not_found', employee_id, None)
    end = last_service_end(db, employee_id)
    if end is None:
        return _incomplete('last_work_day_not_recorded', employee_id, None)
    dim = monthrange(end.year, end.month)[1]
    problem, basic, worked, salary, context = _salary(db, emp, end, dim)
    if problem:
        return _incomplete(problem, employee_id, end)
    try:
        leave = clearance_leave_line(latest_decision(db, employee_id, end))
    except (KeyError, ValueError, TypeError):   # malformed saved decision (ClearanceDuesError is a ValueError)
        return _incomplete('leave_decision_unreadable', employee_id, end)
    before, inside, after = split_advance(advance_installments(db, employee_id), end)
    advance = inside + after
    row = db.execute(select(PayrollItem, PayrollRun.status).join(
        PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id).where(
        PayrollItem.employee_id == employee_id, PayrollRun.period_start == end.replace(day=1)).order_by(
        PayrollRun.id.desc()).limit(1)).first()
    item = (row[0].id, row[1]) if row else None
    salary = _net_of_deductions(db, emp, end, basic, salary, context, row[0] if row else None)
    if salary is None:
        return _incomplete('deductions_exceed_salary', employee_id, end, basic_salary=basic, days_in_month=dim,
                           days_worked=worked)
    # Every amount payable is stored in whole pounds (final-review choices:41 — the clearance form rounds to whole pounds (7 Dec 2026 11:30), item 6): the rule the printed pages already
    # follow, applied where the amount is kept. The settlement and payroll reach that whole pound by different routes,
    # so they are not the same figure:
    #   - here every line is taken to whole pounds first (the salary line, the leave line, the advance), then added up,
    #     which is what the printed sheet needs: its lines add to the total it states (Mo, 6 Dec 2026 22:17-22:19, through Main);
    #   - payroll rounds the net once, at the end (payroll_workflow.py: item.net_pay = printed_pounds(net)).
    # Half a pound on a line therefore moves the settlement by a pound while it moves the net by a pound too, but in a
    # different direction when the other lines are whole. Measured on 10 Dec 2026: 33.7% of the cases
    # reviewed differ by a pound or more. Example: base 1000.00 less a 100.50 leave line is 899.50, which payroll pays as 900.00 while this
    # settlement states 899.00 (1000 - 101). The difference is expected, not a defect, and neither figure is adjusted
    # to match the other. exact_net keeps the unrounded sum so a caller can see both.
    exact_net = net_dues(salary, leave, advance)
    net = printed_net_dues(salary, leave, advance)
    if before > 0:
        reason = 'advance_installment_before_month_unapplied'
    elif net.status != 'complete':
        reason = net.reason
    elif leave_fresh is None:
        reason = 'leave_freshness_unchecked'
    elif leave_fresh is not True:
        reason = 'leave_decision_stale'
    else:
        reason = 'ok'
    status = 'complete' if reason == 'ok' else 'incomplete'
    return ClearancePrefill(status, reason, employee_id, end, basic, dim, worked, salary, leave, leave_fresh,
        advance, before, inside, after, net if status == 'complete' else None,
        item[1] if item else None, item[0] if item else None,
        exact_net if status == 'complete' else None,
        recorded_open_debt=open_debt_total(db, employee_id),
        settlement_finalizable=settlement_can_finalize(db, employee_id))


def check_leave_fresh(db, employee_id, identity) -> bool:
    """True only when the saved leave decision's evidence digest still equals a fresh recomputation
    (register, payroll and leave drift show up there). Any failure or missing piece is False."""
    end = last_service_end(db, employee_id)
    if end is None:
        return False
    try:
        payload = latest_decision(db, employee_id, end)
        if payload is None or not payload.get('selection_id'):
            return False
        employee = employee_of_selection(db, payload['selection_id'])
        if employee.id != employee_id:
            return False
        info = through_date_information(db, selection_id=payload['selection_id'], employee=employee, end=end,
                                        identity=identity)
        digest = info['evidence'].evidence_sha256
        # Cash-out days recorded after the decision can push the cap below the decided days: stale, re-decide.
        if Fraction(payload['days']) > info['cap']:
            return False
    except (ValueError, KeyError, TypeError):
        return False
    return leave_line_fresh(clearance_leave_line(payload), payload, digest)


REASONS_AR = {
    'employee_not_found': 'الموظف غير موجود.',
    'last_work_day_not_recorded': 'آخر يوم عمل غير مسجل في فترة خدمة الموظف. سجله أولاً.',
    'salary_history_inconsistent': 'سجل تغييرات الراتب غير متسق. راجع سجل الموظف قبل الحساب.',
    'daily_hours_change_in_month': 'تغيرت ساعات العمل اليومية داخل شهر الإخلاء ولا توجد قاعدة مسجلة. أدخل المبالغ بعد المراجعة.',
    'advance_installment_before_month_unapplied': 'يوجد قسط سلفة من شهر سابق لم يُخصم. راجع السلف قبل الحساب.',
    'leave_freshness_unchecked': 'لم يُتحقق من قرار الإجازة بعد.',
    'leave_decision_stale': 'تغيرت بيانات قرار الإجازة بعد حفظه. أعد حفظ القرار من شاشة قرار الإجازة.',
    'leave_line_incomplete': 'قرار الإجازة غير موجود أو غير مكتمل. احفظه من شاشة قرار الإجازة.',
    'leave_decision_unreadable': 'قرار الإجازة المحفوظ غير مقروء. أعد حفظه من شاشة قرار الإجازة.',
    'advance_balance_unknown': 'رصيد السلفة غير معروف.',
    'salary_incomplete': 'تعذر حساب الراتب.',
}


def reason_ar(reason):
    return REASONS_AR.get(reason, 'تعذر احتساب المستحقات تلقائياً. راجع البيانات المصدر.')

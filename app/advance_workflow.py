"""Salary advance workflow with monthly caps and next-payroll tracking."""
from datetime import date
from decimal import Decimal
from app.money_input import exact_amount
from app.payroll_math import money

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.advance_policy import current_policy, lock_policy, request_rates
from app.open_month import next_month, place_month, today_cairo
from app.models import utcnow, AdvanceInstallment, AdvanceRequest, AuditLog, Employee


RESERVING_STATUSES = ("pending", "approved", "paid")
# Mo (29 Nov 2026, 12:42:42 AM): the cap exception is for the HR manager (system_admin) and the finance manager only.
CAP_EXCEPTION_ROLES = ("system_admin", "finance")
# Window exception (item 4, letter j): the day 15-22 window stays the rule. Roles that may grant the exception: system admin and finance
# manager (answer to Q4.1 on 30 Nov 2026 17:56, option 2). Change this one line to change the roles.
WINDOW_EXCEPTION_ROLES = ("system_admin", "finance")
# Mo (29 Nov 2026 1:22:48 AM, "توصيتك", reply to the question whether the exception has an upper limit): the exception HAS an upper limit.
# The number is Mo's decision: Mo, 29 Nov 2026 1:57:32 AM, text "جوبتك 50%" (exact spelling), a native reply to the assistant's 1:27:49 AM mockup message that said the 50% was provisional (Mo wrote only the 50%; "of basic, twice the 25% cap" is the assistant's reading, as the cap is on basic per Mo 12:41:54 AM). The month's total of regular advances, exception included, may not
# exceed 100% of the same basis the 25% cap uses (four times the cap). Mo set it at 50% on 29 Nov 2026 and the ceiling
# became 100% of basic on 5 Dec 2026 (migration 0123_advance_exception_100, "Move the stored default of the exception
# ceiling to 100% of basic").
# Mo's decision, 5 Dec 2026: the exception ceiling is 100% of the cap basis (it was 50%).
# This replaces the 29 Nov figure above; the exception still needs a reason and one of the two roles above.
CAP_EXCEPTION_MAX_RATE = Decimal("1.00")
# Screen choice (Mo, 29 Nov 2026 1:58:45 AM, text "1", a native reply to the assistant's 1:27:49 AM mockup image, answering the 1:27:51 AM question
# "1 = تظهر دايمًا لمدير الموارد ومدير المالية، زي الصورة (توصيتي، الأبسط) / 2 = تظهر بس لما المبلغ يعدّي 25%";, the reply link
# matches the same message as his 50% reply): the exception tick-box is ALWAYS visible to the HR manager and the finance manager, as in the mockup
# (mockup-advances-cap-exception.png). The template is NOT changed yet: it is built when Instinct says start.


class CapExceptionError(ValueError):
    """The cap exception was asked for by a role that may not, without a reason, or where it makes no sense."""


class WindowExceptionError(ValueError):
    """The window exception was asked for by a role that may not, without a reason, or with a reason but no flag."""



class AdvanceError(ValueError):
    """A refusal that carries the code the route reports.

    The routes used to pick a message by matching the English text, so any wording change silently changed the page
    The code travels with the refusal instead.
    """

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def payroll_month_for_advance(request_date: date) -> date:
    """Provisional salary period stored when the advance is requested.

    The real first deduction month is set when HR confirms the payment (see
    mark_advance_paid); payroll is paid on the fifth of the following month.
    """
    return date(request_date.year, request_date.month, 1)


def next_payroll_month(request_date: date) -> date:
    if request_date.month == 12:
        return date(request_date.year + 1, 1, 1)
    return date(request_date.year, request_date.month + 1, 1)


def reserved_amount(db: Session, employee_id: int, payroll_month: date, exclude_id: int | None = None) -> Decimal:
    """What the month already reserves in regular advances, which is the only kind the 25% cap measures.

    Item 4 of the payroll rules the owner approved (26-28 Nov 2026, «موافق» on all twelve items at 16:32) reads
    "Installment advances (1-36 months, outside the 25% cap) stay": an installment advance is outside the cap, so it
    neither counts against the month's room nor is refused by it. A change on 10 Dec 2026 that put both kinds under
    the cap was withdrawn the same day, after the decision log was checked (10 Dec 2026).
    """
    statement = select(func.coalesce(func.sum(AdvanceRequest.amount), 0)).where(
        AdvanceRequest.employee_id == employee_id,
        AdvanceRequest.payroll_month == payroll_month,
        AdvanceRequest.status.in_(RESERVING_STATUSES),
        AdvanceRequest.advance_type == "regular",
    )
    if exclude_id is not None:
        statement = statement.where(AdvanceRequest.id != exclude_id)
    value = db.scalar(statement)
    # Explicit half-up rather than the decimal context default: a stray extra digit must round the way the payroll
    # rounds it, not half-to-even here (AMT-1).
    return money(Decimal(str(value or 0)))


def advance_cap_basis(db: Session, employee_id: int, payroll_month: date, basic_salary: Decimal) -> Decimal:
    """Base of the regular-advance limit: BASIC SALARY ONLY. Owner decision (29 Nov 00:41:54, i.e. 12:41:54 AM, relayed by
    the main agent): no performance bonus or other bonus enters the cap. db, employee_id and
    payroll_month are kept so callers do not change."""
    return Decimal(str(basic_salary))


def _audit(db: Session, *, actor: str, action: str, request: AdvanceRequest, old: str, new: str, reason: str) -> None:
    db.add(AuditLog(
        actor=actor,
        action=action,
        entity_type="advance_request",
        entity_id=str(request.id),
        old_value=old,
        new_value=new,
        reason=reason,
    ))


def _recheck_cap_exception(db: Session, request: AdvanceRequest, month: date, actor: str, message: str) -> None:
    """A flagged request is re-checked against the exception limit in the month it will really be deducted (approve and paid steps).

    The month's other reserved regular advances plus this one may not pass the exception limit. cap_exception_over is recomputed;
    when the request now fits under the plain cap the flag is cleared (audited), because the stored check requires over > 0."""
    basis = advance_cap_basis(db, request.employee_id, month, Decimal(request.salary_basis))
    ordinary_rate, exceptional_rate = request_rates(request)
    cap = money(basis * ordinary_rate)
    limit = money(basis * exceptional_rate)
    others = reserved_amount(db, request.employee_id, month, exclude_id=request.id)
    amount = Decimal(request.amount)
    if others + amount > limit:
        raise AdvanceError("request_cap", message)
    over = money(min(amount, others + amount - cap))
    if over <= 0:
        request.cap_exception = False
        request.cap_exception_over = None
        _audit(db, actor=actor, action="advance_cap_exception_cleared", request=request,
               old=str(request.cap_exception_reason or ""), new="fits under the cap",
               reason="The request fits under the plain cap in the deduction month; the exception flag was cleared.")
    elif over != Decimal(request.cap_exception_over or 0):
        _audit(db, actor=actor, action="advance_cap_exception_over_changed", request=request,
               old=str(request.cap_exception_over), new=str(over),
               reason="The part above the cap was recomputed for the deduction month.")
        request.cap_exception_over = over


def create_advance(
    db: Session,
    *,
    employee_id: int,
    request_date: date,
    amount: Decimal,
    reason: str,
    advance_type: str,
    actor: str,
    submission_key: str | None = None,
    cap_exception: bool = False,
    cap_exception_reason: str | None = None,
    actor_role: str | None = None,
    window_exception: bool = False,
    window_exception_reason: str | None = None,
) -> AdvanceRequest:
    """cap_exception (upper limit 100% of the cap basis: Mo's decision, see CAP_EXCEPTION_MAX_RATE; WRITER DEFAULTS, questions open for Mo: covers this one advance, no second approver).
    It needs a written reason and an actor_role of system_admin or finance; the part above the cap is stored for reports.
    window_exception (item 4, letter j): skips ONLY the day 15-22 window; the current-month and not-in-future checks below still apply.
    It needs a written reason and an actor_role in WINDOW_EXCEPTION_ROLES; both advance types may use it (the window rule blocks both).
    The flag is stored only when the request date really falls outside the window."""
    reason_for_exception = (cap_exception_reason or "").strip()
    if cap_exception:
        if actor_role not in CAP_EXCEPTION_ROLES:
            raise CapExceptionError("Only the HR manager and the finance manager may approve a cap exception.")
        if advance_type != "regular":
            raise CapExceptionError("A cap exception applies to a regular advance only.")
        if len(reason_for_exception) < 3:
            raise CapExceptionError("A written reason is required for a cap exception.")
    elif reason_for_exception:
        raise CapExceptionError("A cap exception reason was given without asking for the exception.")
    reason_for_window_exception = (window_exception_reason or "").strip()
    if window_exception:
        if actor_role not in WINDOW_EXCEPTION_ROLES:
            raise WindowExceptionError("Only the HR manager and the finance manager may approve a window exception.")
        if len(reason_for_window_exception) < 3:
            raise WindowExceptionError("A written reason is required for a window exception.")
    elif reason_for_window_exception:
        raise WindowExceptionError("A window exception reason was given without asking for the exception.")
    outside_window = request_date.day < 15 or request_date.day > 22
    if outside_window and not window_exception:
        raise AdvanceError("request_window", "Advance requests are allowed only from day 15 through day 22.")
    today = today_cairo()
    if request_date > today:
        raise AdvanceError("request_future", "An advance request date cannot be in the future.")
    if (request_date.year, request_date.month) != (today.year, today.month):
        raise AdvanceError("request_month", "Advance requests must be recorded in the current month.")
    if advance_type not in {"regular", "installment"}:
        raise AdvanceError("request_type", "Invalid advance type.")
    # The typed figure is parsed once: more than two decimals is refused instead of rounded by the column, and a huge
    # amount is refused with the amount code instead of overflowing Numeric(12, 2) into a failure page (AMT-1, Instinct
    # 10 Dec 2026). The parsed amount is what the cap compares and what is stored.
    try:
        amount = exact_amount(amount)
    except ValueError as exc:
        # Its own code, and one per reason: the shared request_amount sentence talks about the date window and the cap,
        # so an amount the columns cannot hold read as a sentence about something else, and one blanket amount sentence
        # made a word, a third decimal and a value of infinity read the same (AMT-1, 14 Dec 2026).
        # Each reason names its own code here, where the dead-code guard can see it: a code that only appears as a
        # dictionary value is a code the guard cannot prove anything sends.
        reason = getattr(exc, "reason", "")
        if reason == "too_many_decimals":
            code = "request_amount_decimals"
        elif reason == "not_a_number":
            code = "request_amount_number"
        elif reason == "not_finite":
            code = "request_amount_special"
        elif reason == "not_positive":
            code = "request_amount_positive"
        elif reason == "too_large":
            code = "request_amount_large"
        else:
            code = "request_amount_invalid"
        raise AdvanceError(code, str(exc)) from exc
    if not reason.strip():
        raise AdvanceError("request_amount", "Enter a positive amount and a reason.")

    lock_policy(db)
    ordinary_percent, exceptional_percent, _policy_id = current_policy(db)
    employee = db.scalar(
        select(Employee).where(Employee.id == employee_id).with_for_update()
    )
    if employee is None or employee.status != "active":
        raise AdvanceError("employee_inactive", "The employee is not active.")
    if submission_key is not None:
        submission_key = submission_key.strip()
        if len(submission_key) < 32 or len(submission_key) > 80:
            raise AdvanceError("request_key", "Invalid advance submission key.")
        previous_submission = db.scalar(
            select(AuditLog).where(
                AuditLog.action == "advance_submission_accepted",
                AuditLog.entity_type == "advance_submission",
                AuditLog.entity_id == submission_key,
            ).limit(1)
        )
        if previous_submission is not None:
            try:
                previous_request_id = int(previous_submission.new_value or "")
            except ValueError as exc:
                raise AdvanceError("request_key", "The previous advance submission record is invalid.") from exc
            previous_request = db.get(AdvanceRequest, previous_request_id)
            if previous_request is None:
                raise AdvanceError("request_key", "The previous advance submission no longer exists.")
            if (previous_request.employee_id != employee_id or previous_request.advance_type != advance_type
                    or Decimal(str(previous_request.amount)) != Decimal(str(amount))):
                raise AdvanceError("request_key", "This submission key was already used for a different advance request.")
            return previous_request

    salary = Decimal(str(employee.basic_salary))
    if salary <= 0:
        raise AdvanceError("request_basic", "The employee must have a positive basic salary.")

    payroll_month = payroll_month_for_advance(request_date)
    exception_over = None
    # The 25% cap measures regular advances. An installment advance is outside it (item 4 of the payroll rules the
    # owner approved on 16:32, 28 Nov 2026), so it is created without a cap check and without an exception flag.
    if advance_type == "regular":
        cap = money(advance_cap_basis(db, employee_id, payroll_month, salary) * (ordinary_percent / 100))
        already_reserved = reserved_amount(db, employee_id, payroll_month)
        if already_reserved + amount > cap:
            if not cap_exception:
                raise AdvanceError(
                    "request_cap",
                    f"Monthly advance limit is {cap}; already reserved: {already_reserved}.",
                )
            # Only this request's own share above the cap (an earlier exception already used up part of the room).
            exception_over = money(min(amount, already_reserved + amount - cap))
            limit = money(advance_cap_basis(db, employee_id, payroll_month, salary) * (exceptional_percent / 100))
            if already_reserved + amount > limit:
                raise CapExceptionError(
                    f"A cap exception cannot take the month's advances above {limit}; already reserved: {already_reserved}."
                )

    request = AdvanceRequest(
        employee_id=employee_id,
        request_date=request_date,
        payroll_month=payroll_month,
        amount=amount,
        salary_basis=salary,
        ordinary_percent_snapshot=ordinary_percent,
        exceptional_percent_snapshot=exceptional_percent,
        advance_type=advance_type,
        reason=reason.strip(),
        status="pending",
        created_by=actor,
    )
    if exception_over is not None:
        # The flag is stored only when the request really goes over the cap; a request that fits is an ordinary one.
        request.cap_exception = True
        request.cap_exception_reason = reason_for_exception
        request.cap_exception_by = actor
        request.cap_exception_at = utcnow()
        request.cap_exception_over = exception_over
    if window_exception and outside_window:
        # The flag is stored only when the request date really falls outside the window; one dated inside is an ordinary request.
        request.window_exception = True
        request.window_exception_reason = reason_for_window_exception
        request.window_exception_by = actor
        request.window_exception_at = utcnow()
    db.add(request)
    db.flush()
    _audit(
        db, actor=actor, action="advance_requested", request=request,
        old="", new=f"{amount}|{payroll_month.isoformat()}",
        reason=reason.strip(),
    )
    if cap_exception and exception_over is None:
        _audit(
            db, actor=actor, action="advance_cap_exception_not_needed", request=request,
            old="", new=str(amount), reason=reason_for_exception,
        )
    if exception_over is not None:
        _audit(
            db, actor=actor, action="advance_cap_exception", request=request,
            old="", new=f"{amount}|over={exception_over}",
            reason=reason_for_exception,
        )
    if window_exception and not outside_window:
        _audit(
            db, actor=actor, action="advance_window_exception_not_needed", request=request,
            old="", new=request_date.isoformat(), reason=reason_for_window_exception,
        )
    if window_exception and outside_window:
        _audit(
            db, actor=actor, action="advance_window_exception", request=request,
            old="day 15-22", new=request_date.isoformat(), reason=reason_for_window_exception,
        )
    if submission_key is not None:
        db.add(AuditLog(
            actor=actor,
            action="advance_submission_accepted",
            entity_type="advance_submission",
            entity_id=submission_key,
            old_value=None,
            new_value=str(request.id),
            reason="Idempotency key for the advance request form.",
        ))
    return request


def create_installments(db: Session, request: AdvanceRequest, installment_count: int, actor: str) -> list[AdvanceInstallment]:
    """Persist the approved repayment schedule exactly once."""
    from app.advance_repayment_schedule import build_repayment_schedule

    existing = db.scalars(
        select(AdvanceInstallment)
        .where(AdvanceInstallment.advance_request_id == request.id)
        .order_by(AdvanceInstallment.installment_number)
    ).all()
    if existing:
        if len(existing) != installment_count:
            raise AdvanceError("approve_schedule_conflict", "Advance installment schedule already exists with a different count.")
        return existing

    schedule = build_repayment_schedule(
        Decimal(request.amount), request.request_date, installment_count
    )
    rows = [
        AdvanceInstallment(
            advance_request_id=request.id,
            installment_number=item["installment_number"],
            amount=item["amount"],
            payroll_month=item["payroll_month"],
            scheduled_payment_date=item["pay_date"],
            status="scheduled",
            created_at=utcnow(),
        )
        for item in schedule
    ]
    db.add_all(rows)
    db.flush()
    return rows


def _lock_request(db: Session, request: AdvanceRequest) -> AdvanceRequest:
    """Lock the advance row and re-read it, so a stale in-session copy never decides the status check."""
    locked = db.scalar(
        select(AdvanceRequest).where(AdvanceRequest.id == request.id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if locked is None:
        raise AdvanceError("request_missing", "The advance request no longer exists.")
    return locked


def approve_advance(db: Session, request: AdvanceRequest, actor: str, installment_count: int = 1) -> None:
    request = _lock_request(db, request)
    if request.status != "pending":
        raise AdvanceError("approve_state", "Only a pending advance can be approved.")
    employee = db.scalar(
        select(Employee).where(Employee.id == request.employee_id).with_for_update()
    )
    if employee is None or employee.status != "active":
        raise AdvanceError("employee_inactive", "The employee is not active.")
    if request.advance_type == "regular" and request.cap_exception:
        _recheck_cap_exception(db, request, request.payroll_month, actor, "The monthly advance limit would be exceeded.")
    elif request.advance_type == "regular":
        # The cap measures regular advances only; an installment advance is outside it.
        cap = money(advance_cap_basis(db, request.employee_id, request.payroll_month, Decimal(request.salary_basis)) * request_rates(request)[0])
        already_reserved = reserved_amount(
            db, request.employee_id, request.payroll_month, exclude_id=request.id
        )
        if already_reserved + Decimal(request.amount) > cap:
            raise AdvanceError("approve_cap", "The monthly advance limit would be exceeded.")
    if request.advance_type == "regular":
        if installment_count != 1:
            raise AdvanceError("approve_regular_installments", "Regular advances must be deducted as one monthly advance.")
    elif installment_count < 1 or installment_count > 36:
        raise AdvanceError("approve_installments", "Installment count must be between 1 and 36.")
    create_installments(db, request, installment_count, actor)
    request.status = "approved"
    request.approved_by = actor
    request.approved_at = utcnow()
    _audit(
        db, actor=actor, action="advance_approved", request=request,
        old="pending", new="approved", reason=request.reason,
    )


def reverse_advance_payment(db: Session, request: AdvanceRequest, actor: str, *, reason: str) -> None:
    """Undo "paid" on an advance that was never handed over, with a written reason in the audit trail.

    A paid advance is what payroll deducts from, and nothing reversed it: HR confirming a payment that never happened
    left the employee paying an installment every month for good, and the wrong payment date moved the first deduction
    to the wrong month with no way to correct it (10 Dec 2026).

    The request goes back to approved and its schedule is free again, so marking it paid a second time with the right
    date is the correction. It is refused once an installment has been applied by payroll: the money is in a run, and
    reversing the confirmation here would leave that run deducting an advance that says it was never paid.
    """
    request = _lock_request(db, request)
    reason = (reason or "").strip()
    if request.status != "paid":
        raise AdvanceError("reverse_state", "Only a paid advance can be reversed.")
    if not reason:
        raise AdvanceError("reverse_reason", "A written reason is required to reverse the payment.")
    if len(reason) > 300:
        raise AdvanceError("reverse_reason", "The reason must be 300 characters or fewer.")
    rows = db.scalars(
        select(AdvanceInstallment)
        .where(AdvanceInstallment.advance_request_id == request.id)
        .order_by(AdvanceInstallment.installment_number)
        .with_for_update()
    ).all()
    applied = [row for row in rows if row.status == "applied" or row.applied_payroll_run_id is not None]
    if applied:
        month = min(row.payroll_month for row in applied)
        # No step is invented: the deduction is in a payroll run, and the page says so instead of pointing at a
        # correction that does not exist for an applied installment.
        raise AdvanceError(
            "reverse_applied",
            "An installment of this advance was already deducted by payroll (month %s), so the payment cannot be "
            "reversed from here." % month.strftime("%Y-%m"))
    previous_month = request.payroll_month
    request.status = "approved"
    request.paid_date = None
    request.paid_by = None
    request.paid_at = None
    request.retroactive_for_month = None
    request.late_payment_reason = None
    _audit(
        db, actor=actor, action="advance_payment_reversed", request=request,
        old="paid", new="approved",
        reason=(f"Payment confirmation reversed: {reason}. Deduction month was {previous_month:%d/%m/%Y}; "
                f"the schedule is free again and no installment was applied by payroll."),
    )
    from app.payroll_workflow import refresh_draft_for_month
    refresh_draft_for_month(db, previous_month, actor)   # a draft that had taken the installment drops it


def reject_advance(db: Session, request: AdvanceRequest, actor: str, reason: str) -> None:
    request = _lock_request(db, request)
    if request.status != "pending":
        raise AdvanceError("reject_state", "Only a pending advance can be rejected.")
    if not reason.strip():
        raise AdvanceError("reject_reason", "A rejection reason is required.")
    request.status = "rejected"
    request.rejected_by = actor
    request.rejected_at = utcnow()
    request.rejection_reason = reason.strip()
    _audit(
        db, actor=actor, action="advance_rejected", request=request,
        old="pending", new="rejected", reason=reason.strip(),
    )


def _reschedule_unpaid_installments(db: Session, request: AdvanceRequest, first_month: date) -> None:
    """Move the not-yet-consumed schedule so installment 1 falls in first_month. Amounts and count stay.

    Only rows that no run has used can move; payroll takes installments of paid advances only, so the
    rows of an approved, unpaid advance are always free."""
    from app.advance_repayment_schedule import build_repayment_schedule

    rows = db.scalars(
        select(AdvanceInstallment)
        .where(AdvanceInstallment.advance_request_id == request.id)
        .order_by(AdvanceInstallment.installment_number)
        .with_for_update()
    ).all()
    if not rows:
        raise AdvanceError("paid_no_schedule", "The advance has no installment schedule.")
    if any(r.status != "scheduled" or r.applied_payroll_run_id is not None for r in rows):
        raise AdvanceError("paid_schedule_used", "The installment schedule was already used by payroll.")
    schedule = build_repayment_schedule(Decimal(request.amount), first_month, len(rows))
    for row, item in zip(reversed(rows), reversed(schedule)):  # latest first: no unique-month clash
        row.payroll_month = item["payroll_month"]
        row.scheduled_payment_date = item["pay_date"]
        db.flush()


def mark_advance_paid(
    db: Session, request: AdvanceRequest, actor: str,
    paid_on: date | None = None, reason: str | None = None, today: date | None = None,
    start_delay_months: int = 0,
) -> date:
    """Confirm the payment. The month of the REAL payment date decides the first installment month.

    Rule (Mo's text of 27 Nov 2026 23:51:32, read in meaning): HR enters the real payment
    date; it is accepted for its own month until the 5th of the next month (the whole 5th). After that, or
    when that month's payroll run is already approved or closed, the first installment goes into the current
    open month with the written reason and a "retroactive for <month>" label. The date is HR's claim and is
    audited. For an installment advance HR may start deducting later than that month (start_delay_months, 0 to
    2; Mo's text of 28 Nov 2026 03:46:24, read in meaning); never earlier. Returns the
    first deduction month."""
    request = _lock_request(db, request)
    if request.status != "approved":
        raise AdvanceError("paid_state", "Only an approved advance can be marked as paid.")
    today = today or today_cairo()
    paid_on = paid_on or today
    if paid_on > today:
        raise AdvanceError("paid_date_future", "The payment date cannot be in the future.")
    if paid_on < request.request_date:
        raise AdvanceError("paid_date_before_request", "The payment date cannot be before the request date.")
    first_month, retroactive_for = place_month(db, paid_on, today)
    if not isinstance(start_delay_months, int) or not 0 <= start_delay_months <= 2:
        raise AdvanceError("paid_start_delay", "The deduction start delay must be between 0 and 2 months.")
    if start_delay_months and request.advance_type != "installment":
        raise AdvanceError("paid_installment_only", "Only an installment advance can start deducting later.")
    for _ in range(start_delay_months):
        first_month = next_month(first_month)
    reason = (reason or "").strip()
    if retroactive_for is not None and not reason:
        raise AdvanceError("paid_reason", "A reason is required when the payment month is already closed.")
    # Mo, 2 Dec 2026 18:45 (relayed; replaces the 28 Nov "next run" behavior): the first installment is deducted
    # in the payroll month of the payment date, even when that month's draft is already prepared (the draft is
    # refreshed below). Approved or closed months were already handled by place_month.
    if first_month != request.payroll_month and request.advance_type == "regular" and request.cap_exception:
        _recheck_cap_exception(db, request, first_month, actor, "The monthly advance limit would be exceeded in the deduction month.")
    elif first_month != request.payroll_month and request.advance_type == "regular":
        cap = money(advance_cap_basis(db, request.employee_id, first_month, Decimal(request.salary_basis)) * request_rates(request)[0])
        if reserved_amount(db, request.employee_id, first_month, exclude_id=request.id) + Decimal(request.amount) > cap:
            raise AdvanceError("paid_cap", "The monthly advance limit would be exceeded in the deduction month.")
    previous_month = request.payroll_month
    _reschedule_unpaid_installments(db, request, first_month)
    request.payroll_month = first_month
    request.paid_date = paid_on
    request.retroactive_for_month = retroactive_for
    request.late_payment_reason = reason or None
    request.status = "paid"
    request.paid_by = actor
    request.paid_at = utcnow()
    _audit(
        db, actor=actor, action="advance_paid", request=request,
        old="approved", new="paid",
        # Dates in this sentence are read by the owner on /audit, so they print the way every other date on the
        # program prints, not as ISO.
        reason=(f"Payment confirmed by HR administrator; payment date entered by HR {paid_on:%d/%m/%Y} "
                f"(HR's claim); first deduction month {first_month:%d/%m/%Y} "
                f"(start delay {start_delay_months} month(s)) (request month "
                f"{previous_month:%d/%m/%Y})"
                + (f"; retroactive for {retroactive_for:%d/%m/%Y}: {reason}" if retroactive_for else "")
                + "."),
    )
    from app.payroll_workflow import refresh_draft_for_month
    refresh_draft_for_month(db, first_month, actor)  # a draft of that month takes the installment in
    return first_month

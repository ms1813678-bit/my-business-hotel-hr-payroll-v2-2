"""HR-administered employee sanctions and rewards with acknowledgement history."""
import calendar
from datetime import date
from decimal import Decimal, InvalidOperation
from app.money_input import exact_amount
from app.payroll_math import money

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import utcnow, AuditLog, Employee, EmployeeChange, StaffAction
from app.open_month import first_of_month, place_month, today_cairo


SANCTION_CATEGORIES = {
    "verbal_notice", "first_warning", "final_warning",
    "salary_deduction", "suspension", "custom",
}
# Reward types from the 19-item list (comment is not an approval record); 13 leave-day
# reward and 18 real promotion/raise are deliberately NOT reward categories. Types 1-11 always carry money into payroll.
FINANCIAL_REWARD_CATEGORIES = {
    "financial_reward",
    "reward_outstanding_performance",
    "reward_attendance_commitment",
    "reward_occupancy_sales",
    "reward_employee_of_month",
    "reward_guest_service",
    "reward_exceptional_overtime",
    "reward_season_holiday",
    "reward_service_years",
    "reward_suggestion_savings",
    "reward_training_allowance"
}
NONFINANCIAL_REWARD_CATEGORIES = {
    "gift_voucher", "certificate", "commendation", "thank_letter",
    "promotion_recommendation", "custom",
}
REWARD_CATEGORIES = FINANCIAL_REWARD_CATEGORIES | NONFINANCIAL_REWARD_CATEGORIES

CATEGORY_LABELS_AR = {
    "verbal_notice": "تنبيه شفهي",
    "first_warning": "إنذار أول",
    "final_warning": "إنذار نهائي",
    "salary_deduction": "خصم من الراتب",
    "suspension": "إيقاف عن العمل",
    "attendance_adjustment": "تسوية حضور",
    "financial_reward": "مكافأة مالية",
    "reward_outstanding_performance": "مكافأة أداء متميز",
    "reward_attendance_commitment": "مكافأة حضور والتزام",
    "reward_occupancy_sales": "مكافأة إشغال/مبيعات",
    "reward_employee_of_month": "موظف الشهر",
    "reward_guest_service": "خدمة ضيف متميزة",
    "reward_exceptional_overtime": "عمل إضافي استثنائي أو طوارئ",
    "reward_season_holiday": "موسم أو عيد",
    "reward_service_years": "سنوات الخدمة",
    "reward_suggestion_savings": "اقتراح تحسين أو توفير تكلفة",
    "reward_training_allowance": "بدل أو مكافأة تدريب وتطوير",
    "gift_voucher": "هدية عينية أو قسيمة شراء",
    "thank_letter": "خطاب شكر في الملف",
    "certificate": "شهادة تقدير",
    "commendation": "إشادة",
    "promotion_recommendation": "توصية بالترقية",
    "custom": "نوع مخصص",
}


def create_staff_action(
    db: Session,
    *,
    employee_id: int,
    kind: str,
    category: str,
    title: str,
    is_financial: bool,
    amount: Decimal | None,
    payroll_month,
    reason: str,
    actor: str,
    today: date | None = None,
    retroactive_for_override: date | None = None,
    refund_days=None,
) -> StaffAction:
    if kind not in {"sanction", "reward"}:
        raise ValueError("Invalid staff action type.")
    allowed = SANCTION_CATEGORIES if kind == "sanction" else REWARD_CATEGORIES
    if retroactive_for_override is not None:
        allowed = allowed | {"attendance_adjustment"}  # only the attendance adjustment workflow passes this
    if category not in allowed:
        raise ValueError("Invalid category for this action.")
    if not title.strip() or not reason.strip():
        raise ValueError("A title and reason are required.")
    employee = db.scalar(
        select(Employee).where(Employee.id == employee_id).with_for_update()
    )
    if employee is None or employee.status != "active":
        raise ValueError("The employee is not active.")
    if category in {"salary_deduction", "attendance_adjustment"} and not is_financial:
        raise ValueError("A salary deduction must have a financial amount.")
    if category in FINANCIAL_REWARD_CATEGORIES and not is_financial:
        raise ValueError("A financial reward must have a financial amount.")
    if is_financial:
        if amount is None or payroll_month is None:
            raise ValueError("Financial actions need a positive amount and payroll month.")
        # Same parse as the advance form: no silent rounding of a typed figure, and no amount the columns cannot hold.
        amount = exact_amount(amount)
        if payroll_month.day != 1:
            raise ValueError("Payroll month must be entered as the first day of the month.")
        payroll_month, retroactive_for = place_month(db, payroll_month, today)
        retroactive_for = retroactive_for_override or retroactive_for
        candidates = list(db.scalars(
            select(StaffAction.id).where(
                StaffAction.employee_id == employee_id,
                StaffAction.kind == kind,
                StaffAction.category == category,
                StaffAction.title == title.strip(),
                StaffAction.is_financial.is_(True),
                StaffAction.amount == amount,
                StaffAction.payroll_month == payroll_month,
                StaffAction.reason == reason.strip(),
                StaffAction.status.in_(("draft", "approved")),
            )
        ))
        # No cap on the candidate read: a `.limit(50)` meant that once fifty rows matched, the duplicate could sit
        # outside the window and the same financial action passed and came off the pay twice (review, 10 Dec 2026).
        # The query is narrow (same employee, kind, category, title, amount, month and reason), so the list is short.
        # The refunded days are part of what makes two entries the same entry: refunding a different
        # day of the same month at the same per-day money is a new entry, not a duplicate (money
        # review, 4 Dec 2026). HR must never have to reword a reason to get a second day back.
        wanted_days = None if refund_days is None else set(refund_days)
        for candidate_id in candidates:
            from app.models import RefundedAbsenceDay
            stored_days = set(db.scalars(select(RefundedAbsenceDay.work_date).where(
                RefundedAbsenceDay.staff_action_id == candidate_id)).all())
            if (wanted_days or set()) == stored_days:
                raise ValueError(
                    "An identical active financial action already exists for this employee and payroll month."
                )
    elif amount is not None or payroll_month is not None:
        raise ValueError("Non-financial actions must not include an amount or payroll month.")
    else:
        retroactive_for = None

    item = StaffAction(
        employee_id=employee_id,
        kind=kind,
        category=category,
        title=title.strip(),
        is_financial=is_financial,
        amount=amount,
        payroll_month=payroll_month,
        retroactive_for_month=retroactive_for,
        reason=reason.strip(),
        status="draft",
        created_by=actor,
        acknowledgement_status="pending",
    )
    db.add(item)
    db.flush()
    if refund_days:
        # The refunded days are part of the entry, not a hint: the duplicate check compares them, so a caller that
        # passes them to a function that drops them leaves the refund-day half of that rule inert (review,
        # 10 Dec 2026). One row per day, because a day cannot be refunded twice.
        from app.models import RefundedAbsenceDay
        for day in dict.fromkeys(refund_days):
            db.add(RefundedAbsenceDay(employee_id=employee_id, work_date=day, staff_action_id=item.id))
        db.flush()
    db.add(AuditLog(
        actor=actor,
        action=f"{kind}_created",
        entity_type="staff_action",
        entity_id=str(item.id),
        new_value=f"{category}|{amount or ''}|{payroll_month or ''}"
                  + (f"|retroactive for {retroactive_for}" if retroactive_for else ""),
        reason=reason.strip(),
    ))
    return item


def approve_staff_action(db: Session, item: StaffAction, actor: str, today: date | None = None) -> None:
    if item.status != "draft":
        raise ValueError("Only draft actions can be approved.")
    employee = db.scalar(
        select(Employee).where(Employee.id == item.employee_id).with_for_update()
    )
    if employee is None or employee.status != "active":
        raise ValueError("The employee is not active.")
    if item.is_financial and item.payroll_run_id is None:
        # The month may have closed between drafting and approval: place it again, never lose it.
        placed, retroactive_for = place_month(db, item.payroll_month, today)
        if placed != item.payroll_month:
            db.add(AuditLog(
                actor=actor, action=f"{item.kind}_month_moved", entity_type="staff_action",
                entity_id=str(item.id), old_value=str(item.payroll_month), new_value=str(placed),
                reason=item.reason,
            ))
            item.retroactive_for_month = item.retroactive_for_month or retroactive_for
            item.payroll_month = placed
    if item.is_financial:
        duplicate = db.scalar(
            select(StaffAction.id).where(
                StaffAction.id != item.id,
                StaffAction.employee_id == item.employee_id,
                StaffAction.kind == item.kind,
                StaffAction.category == item.category,
                StaffAction.title == item.title,
                StaffAction.is_financial.is_(True),
                StaffAction.amount == item.amount,
                StaffAction.payroll_month == item.payroll_month,
                StaffAction.reason == item.reason,
                StaffAction.status.in_(("draft", "approved")),
            ).limit(1)
        )
        if duplicate is not None:
            raise ValueError("An identical active financial action already exists.")
    item.status = "approved"
    item.approved_by = actor
    item.approved_at = utcnow()
    db.add(AuditLog(
        actor=actor,
        action=f"{item.kind}_approved",
        entity_type="staff_action",
        entity_id=str(item.id),
        old_value="draft",
        new_value="approved",
        reason=item.reason,
    ))
    if item.is_financial and item.payroll_run_id is None:
        from app.payroll_workflow import refresh_draft_for_month
        refresh_draft_for_month(db, item.payroll_month, actor)  # a draft of that month takes it in


def cancel_staff_action(db: Session, item: StaffAction, actor: str, reason: str) -> None:
    """Cancel an action, and give it back out of a draft payroll run it was already carried into.

    A run captures the entry before anyone approves the month, so an entry that was already carried into a DRAFT run
    used to be impossible to cancel: the money stayed in a month nobody wanted it in, and the only way out was to
    cancel the whole run. Cancelling now releases the entry from the draft and rebuilds the draft without it. Once the
    run is approved or closed the money is committed, and the correction is an opposite entry in the next month, which
    the refusal says out loud (10 Dec 2026).
    """
    if item.status == "cancelled":
        raise ValueError("This action is already cancelled.")
    if not reason.strip():
        raise ValueError("A cancellation reason is required.")
    released_month = None
    if item.payroll_run_id is not None or item.payroll_applied_at is not None:
        from app.models import PayrollRun
        run = db.get(PayrollRun, item.payroll_run_id) if item.payroll_run_id is not None else None
        if run is None or run.status != "draft":
            raise ValueError(
                "The action is already carried into a payroll run that is approved or closed, so it cannot be "
                "removed from here. Record an opposite entry for the same amount in next month's run instead."
            )
        released_month = item.payroll_month
        db.add(AuditLog(
            actor=actor,
            action=f"{item.kind}_released_from_run",
            entity_type="staff_action",
            entity_id=str(item.id),
            old_value=f"run {run.id}",
            new_value="released",
            reason=reason.strip(),
        ))
        item.payroll_run_id = None
        item.payroll_applied_at = None
        db.flush()
    old_status = item.status
    item.status = "cancelled"
    item.cancelled_by = actor
    item.cancelled_at = utcnow()
    item.cancellation_reason = reason.strip()
    db.add(AuditLog(
        actor=actor,
        action=f"{item.kind}_cancelled",
        entity_type="staff_action",
        entity_id=str(item.id),
        old_value=old_status,
        new_value="cancelled",
        reason=reason.strip(),
    ))
    if released_month is not None:
        from app.payroll_workflow import refresh_draft_for_month
        db.flush()
        refresh_draft_for_month(db, released_month, actor)  # the draft rebuilds without this entry


def record_employee_acknowledgement(
    db: Session,
    item: StaffAction,
    actor: str,
    status: str,
    note: str,
) -> None:
    if item.status != "approved":
        raise ValueError("Employee acknowledgement is available only after approval.")
    if status not in {"viewed", "declined"}:
        raise ValueError("Invalid acknowledgement status.")
    if status == "declined" and not note.strip():
        raise ValueError("Record a note when the employee declines to acknowledge.")
    old_status = item.acknowledgement_status
    item.acknowledgement_status = status
    item.acknowledgement_recorded_by = actor
    item.acknowledgement_at = utcnow()
    item.acknowledgement_note = note.strip() or None
    db.add(AuditLog(
        actor=actor,
        action="employee_action_acknowledgement_recorded",
        entity_type="staff_action",
        entity_id=str(item.id),
        old_value=old_status,
        new_value=status,
        reason=note.strip() or "HR recorded that the employee viewed the notice.",
    ))


def _decimal_input(value, message: str) -> Decimal:
    """A typed figure as a Decimal, or the refusal the screen shows. Never a NaN, never an infinity.

    `Decimal(str(days))` alone let a non-finite figure through, because every comparison against a NaN is False, and a
    word raised an InvalidOperation that became a 500. The money path already parsed this way; the day count and the
    salary the suggestion prices did not (review, 16 Dec 2026).
    """
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError, AttributeError) as error:
        raise ValueError(message) from error
    if not number.is_finite():
        raise ValueError(message)
    return number


def _bounded_days(days, days_in_month: int) -> Decimal:
    """A day count the adjustment itself accepts: a finite number, positive, in half days, inside the month.

    The suggested amount was computed from whatever figure the screen sent, so it offered an amount for 1.005 days or
    for 1000 days in a 31-day month, and the entry could then never be saved (review, 16 Dec 2026). One rule, used by
    the suggestion and by the save.
    """
    counted = _decimal_input(days, "The number of days must be a number.")
    if counted <= 0 or counted > days_in_month or (counted * 2) != (counted * 2).to_integral_value():
        raise ValueError("The number of days must be positive, in half days, and within the month.")
    return counted


def suggested_adjustment_amount(basic_salary, days, attendance_month: date) -> Decimal:
    """Days x basic salary / days of that month (Mo, 28 Nov 2026 10:26:41, read in meaning; HR may edit)."""
    days_in_month = calendar.monthrange(attendance_month.year, attendance_month.month)[1]
    counted = _bounded_days(days, days_in_month)
    # The same bounded parse the save uses for a typed amount: no silent rounding of a third decimal, no figure the
    # money columns cannot hold.
    salary = _decimal_input(basic_salary, "The basic salary must be a number.")
    return money(salary * counted / Decimal(days_in_month))


def basic_salary_timeline(db: Session, employee: Employee) -> dict:
    """Basic salary history for the adjustment page: the salary before the first recorded change and each change in order.

    The page script picks the last step whose date is on or before the first day of the chosen month, which is the same
    month-start basis payroll uses (_employee_snapshot_on_date). With no recorded change the current salary is the only value."""
    changes = db.scalars(
        select(EmployeeChange).where(EmployeeChange.employee_id == employee.id, EmployeeChange.field_name == "basic_salary")
        .order_by(EmployeeChange.effective_date, EmployeeChange.id)
    ).all()
    if not changes:
        return {"base": str(employee.basic_salary), "steps": []}
    return {"base": str(changes[0].old_value), "steps": [[c.effective_date.isoformat(), str(c.new_value)] for c in changes]}


NO_ABSENCE_REFUND_MESSAGE = "The payroll item deducted no absence for this month."
EXCESS_REFUND_DAYS_MESSAGE = "The days exceed the absence days that payroll deducted for this month."


def stored_absence_refund(db: Session, employee_id: int, attendance_month: date, dates) -> tuple[Decimal, Decimal]:
    """Refund of wrongly deducted absence days, by date, returning exactly what that month's payroll deducted.

    Each date must be a recorded absence day (U in the day register) of the chosen month and not refunded before.
    Per day the value is the payroll item's OWN stored deduction divided by its stored absence days, times the
    stored weight of that day (1, or 2 when HR raised it); the current salary and weight table are not used for
    the money. The weighted days cannot exceed the item's stored absence days. The sum is rounded once.
    Returns (amount, weighted days). No half days exist.
    """
    from app.models import AbsenceDayWeight, LeaveRegisterEntry, PayrollItem, PayrollRun, RefundedAbsenceDay
    attendance_month = first_of_month(attendance_month)
    dates = list(dates or [])
    if not dates:
        raise ValueError("Enter at least one day.")
    if len(set(dates)) != len(dates):
        raise ValueError("A day can be entered only once.")
    if any(first_of_month(d) != attendance_month for d in dates):
        raise ValueError("Every day must fall inside the chosen month.")
    item = db.scalar(
        select(PayrollItem).join(PayrollRun, PayrollRun.id == PayrollItem.payroll_run_id).where(
            PayrollItem.employee_id == employee_id, PayrollRun.period_start == attendance_month,
            PayrollRun.status.in_(("approved", "closed"))))
    if item is None:
        raise ValueError("No approved or closed payroll item exists for this employee and month.")
    recorded = set(db.scalars(select(LeaveRegisterEntry.work_date).where(
        LeaveRegisterEntry.employee_id == employee_id, LeaveRegisterEntry.code == "U",
        LeaveRegisterEntry.work_date.in_(dates))).all())
    if set(dates) - recorded:
        raise ValueError("Every day must be a recorded absence day.")
    if db.scalars(select(RefundedAbsenceDay.work_date).where(
            RefundedAbsenceDay.employee_id == employee_id, RefundedAbsenceDay.work_date.in_(dates))).first():
        raise ValueError("A day in this list was already refunded.")
    heavy = set(db.scalars(select(AbsenceDayWeight.work_date).where(
        AbsenceDayWeight.employee_id == employee_id, AbsenceDayWeight.work_date.in_(dates))).all())
    weighted_days = Decimal(sum(2 if d in heavy else 1 for d in dates))
    from app.payroll_workflow import deduction_line_amount
    stored_days = Decimal(item.absence_days or 0)
    # The line's effective money, so a cancelled absence line reads zero: that month took no absence money, and the
    # refusal below is the honest answer instead of refunding a deduction the employee never paid.
    stored_deduction = deduction_line_amount(item, "absence_deduction")
    if stored_days <= 0 or stored_deduction <= 0:
        raise ValueError(NO_ABSENCE_REFUND_MESSAGE)
    if weighted_days > stored_days:
        raise ValueError(EXCESS_REFUND_DAYS_MESSAGE)
    # Multiply first, divide last (ORDER-3): dividing first cut the quotient before the multiply and the refund came
    # out a piastre short in 168 of 100,000 measured cases, every one of them low.
    amount = money(stored_deduction * weighted_days / stored_days)
    return amount, weighted_days


def create_attendance_adjustment(
    db: Session,
    *,
    employee_id: int,
    attendance_month: date,
    adjustment: str,
    days,
    amount,
    reason: str,
    actor: str,
    today: date | None = None,
    day_dates=None,
) -> StaffAction:
    """Correct a wrong attendance day of an earlier month in the CURRENT month (no attendance reopen).

    'overpaid' = days counted as present by mistake (deduction); 'missed' = days not counted (addition).
    The entry is a normal draft staff action labelled retroactive for the attendance month (Mo, 23:52:59 on
    27 Nov 2026 and 10:47:13 on 28 Nov 2026, read in meaning).
    """
    today = today or today_cairo()
    current = first_of_month(today)
    attendance_month = first_of_month(attendance_month)
    if attendance_month >= current:
        raise ValueError("An attendance adjustment is for a month that has already ended.")
    if adjustment not in {"overpaid", "missed"}:
        raise ValueError("Invalid attendance adjustment type.")
    refund_amount = None
    if day_dates:
        if adjustment != "missed":
            raise ValueError("A refund by date pays back a wrongly deducted absence.")
        if amount is not None and str(amount).strip() != "":
            raise ValueError("A refund by date takes its amount from payroll; do not enter an amount.")
        refund_amount, days = stored_absence_refund(db, employee_id, attendance_month, day_dates)
    # An entry that is not a number is a refusal the screen can show, not an InvalidOperation that becomes a 500
    # (review, 16 Dec 2026). The same rule as the suggestion above, so the two can never disagree.
    days_in_month = calendar.monthrange(attendance_month.year, attendance_month.month)[1]
    days = _bounded_days(days, days_in_month)
    if not reason.strip():
        raise ValueError("A title and reason are required.")
    employee = db.scalar(select(Employee).where(Employee.id == employee_id))
    if employee is None or employee.status != "active":
        raise ValueError("The employee is not active.")
    if amount is None or str(amount).strip() == "":
        if day_dates:
            amount = refund_amount
        else:
            # Count-only entry: the adjusted month's own salary at month start, never today's.
            from app.payroll_workflow import _employee_snapshot_on_date
            month_salary = _employee_snapshot_on_date(db, employee, attendance_month)[0]["basic_salary"]
            amount = suggested_adjustment_amount(month_salary, days, attendance_month)
    action = create_staff_action(
        db, employee_id=employee_id, kind="sanction" if adjustment == "overpaid" else "reward",
        category="attendance_adjustment",
        title="تسوية حضور",
        is_financial=True, amount=amount, payroll_month=current, today=today, actor=actor,
        reason=f"{reason.strip()} [{days.normalize():f} / {attendance_month:%Y-%m}]",
        retroactive_for_override=attendance_month,
        refund_days=list(day_dates) if day_dates else None,
    )
    return action

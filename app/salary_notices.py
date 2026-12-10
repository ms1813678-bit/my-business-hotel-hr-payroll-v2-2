"""Salary change notices (Mo, 30 Nov 2026, option 1): the rules, the helpers and the badge count.

A salary edit by the HR manager (main screens) or by the finance manager (main screens, or a finance device that sends it
to main) applies at once with effective date and reason. The OTHER manager gets a notice (table salary_change_notices).
The same checks run on the finance screen, on the device screen and when main applies a device's record, so the three
cannot disagree. The assistant never sees any of this.
Writer defaults (not owner decisions): read marks are per database and per role; a notice counts for a manager when the
OTHER role made the edit and this role has not marked it read."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select

from app.models import AuditLog, EmployeeChange, SalaryChangeNotice
from app.open_month import SALARY_CHANGE_CLOSED_MONTH_MESSAGE, salary_change_blocked, today_cairo

ADMIN, FINANCE = "system_admin", "finance"

PROBLEM_MESSAGES = {
    "employee_not_found": "الموظف غير موجود.",
    "reason_invalid": "سبب التعديل مطلوب.",
    "amount_invalid": "قيمة الراتب غير صحيحة.",
    "date_in_future": "تاريخ سريان تعديل بيانات الموظف لا يمكن أن يكون في المستقبل.",
    "date_invalid": "تاريخ سريان التعديل مطلوب.",
    "date_before_hire": "تاريخ سريان التعديل لا يمكن أن يسبق تاريخ تعيين الموظف.",
    "month_closed": SALARY_CHANGE_CLOSED_MONTH_MESSAGE,
    "employee_incomplete": "بيانات هذا الموظف لم تكتمل بعد.",
    "no_change": "الراتب الجديد يساوي الراتب الحالي.",
}


def problem_message(db, emp, problem):
    """The sentence for a problem name. Kept as one entry point so a refusal that needs a value can format it here."""
    return PROBLEM_MESSAGES[problem]


def later_salary_change_date(db, emp):
    """The newest effective date main already applied to this employee's salary, or None."""
    if emp is None or emp.id is None:
        return None
    return db.scalar(select(func.max(EmployeeChange.effective_date)).where(
        EmployeeChange.employee_id == emp.id, EmployeeChange.field_name == "basic_salary"))


def problem_detail(db, emp, problem, language='ar'):
    """The second line under a refusal when it names a value. Only the stale-date refusal does (Main, 10 Dec 2026:
    naming the date the refusal is about is what lets the employee see the problem; the line comes back)."""
    if problem != "date_older_than_later_change":
        return None
    later = later_salary_change_date(db, emp)
    if later is None:
        return None
    # The label is translated before the date is joined to it: a "label: value" node never matches a catalog key,
    # so translate_html cannot help here (Main, 10 Dec 2026).
    from app.i18n import translate_text
    return f"{translate_text('آخر تاريخ سريان', language)}: {later.isoformat()}"


def salary_change_problem(db, emp, new, reason, when):
    """None when the change is acceptable, else a short name (key of PROBLEM_MESSAGES). No values."""
    if emp is None:
        return "employee_not_found"
    if not isinstance(reason, str) or not reason.strip() or reason != reason.strip():
        return "reason_invalid"
    if not isinstance(new, Decimal) or not new.is_finite() or new < 0:
        return "amount_invalid"
    # The range is judged before the two-decimal check. quantize() raises InvalidOperation when the result would carry
    # more digits than the decimal context allows, so Decimal("1E+40"), Decimal("1e400") and a 29-digit entry came back
    # as a 500 instead of amount_invalid (Claude review through Main, 9 Dec 2026, SAL-1).
    if new >= Decimal(10) ** 10:
        return "amount_invalid"
    try:
        if new != new.quantize(Decimal("0.01")):
            return "amount_invalid"
    except InvalidOperation:
        return "amount_invalid"
    if not isinstance(when, date):
        return "date_invalid"
    if emp.hire_date is None:
        return "employee_incomplete"
    if when > today_cairo():
        return "date_in_future"
    if when < emp.hire_date:
        return "date_before_hire"
    if salary_change_blocked(db, when):
        return "month_closed"
    # source: none - reverted, behaviour inherited from 5f7cd790^: an effective date at or before the newest change
    # already applied is accepted here. The refusal that stood here was attributed to a decision and a measurement that
    # no message or recorded decision item supports, and it stopped every employee who had one salary change from
    # taking a second one on the same effective date. A stale salary arriving from an offline device belongs in the
    # conflict list (Mo, 27 Nov 2026 (2)), not in a refusal on the notice screen.
    if emp.status == "incomplete":
        return "employee_incomplete"
    if emp.basic_salary == new:
        return "no_change"
    return None


def apply_salary_change(db, emp, new, when, reason, *, actor_role, actor_label, audit_actor):
    """Apply on main: salary, history row, audit row and the notice (status applied). Caller validated; caller commits."""
    old = emp.basic_salary
    emp.basic_salary = new
    db.add(EmployeeChange(employee_id=emp.id, field_name="basic_salary", old_value=str(old), new_value=str(new),
                          effective_date=when, reason=reason))
    db.add(AuditLog(actor=audit_actor, action="employee_updated", entity_type="employee", entity_id=str(emp.id),
                    old_value=f"basic_salary={old}", new_value=f"basic_salary={new}", reason=reason))
    return add_notice(db, emp, old, new, when, reason, actor_role=actor_role, actor_label=actor_label, status="applied")


def add_notice(db, emp, old, new, when, reason, *, actor_role, actor_label, status):
    notice = SalaryChangeNotice(employee_id=emp.id, old_salary=old, new_salary=new, effective_date=when, reason=reason,
                                actor_role=actor_role, actor_label=actor_label, status=status)
    db.add(notice)
    db.flush()
    return notice


def seen_column(role):
    return "finance_seen_at" if role == FINANCE else "hr_seen_at"


def unseen_count(db, role):
    """How many notices this role has not read: only edits made by the OTHER role, applied ones."""
    if role not in (ADMIN, FINANCE):
        return 0
    other = ADMIN if role == FINANCE else FINANCE
    col = getattr(SalaryChangeNotice, seen_column(role))
    return db.scalar(select(func.count(SalaryChangeNotice.id)).where(
        SalaryChangeNotice.actor_role == other, SalaryChangeNotice.status == "applied", col.is_(None))) or 0

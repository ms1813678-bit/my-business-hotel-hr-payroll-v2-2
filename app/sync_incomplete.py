"""Stage 4c: the administrator completes an employee that was created on a device (source: docs/SYNC_DESIGN.md rules 7 and 8, which
record it as Mo's 27 Nov answers; the original messages were not seen when this was written, the parent agent relayed
them as Q1 and Q5; the notebook and Mo's own messages win). Service code, no route, no screen (a screen needs a mockup to Mo first).

WRITER DEFAULTS, not Mo decisions: salary is entered here as the opening salary, so no effective date or reason is
needed (a salary CHANGE from a device is still refused); the change is journaled like a screen edit (the stage 2 hook
is on for this session), so every device receives position, salary, hours and the status; the service period the
employee screen creates at creation is created here, at completion, starting on the hire date.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import func, select

from app.models import AuditLog, Employee, EmployeeServicePeriod, SyncIncompleteEmployee

INCOMPLETE = "incomplete"


class IncompleteEmployeeError(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def open_incomplete_count(db) -> int:
    """How many device-created employees still wait for the administrator. This is the alert's number."""
    return db.scalar(select(func.count(SyncIncompleteEmployee.id)).where(SyncIncompleteEmployee.completed_at.is_(None))) or 0


def open_incomplete_employees(db):
    """(employee, alert row) pairs, oldest first, for a future list screen."""
    return db.execute(select(Employee, SyncIncompleteEmployee).join(
        SyncIncompleteEmployee, SyncIncompleteEmployee.employee_uid == Employee.sync_uid)
        .where(SyncIncompleteEmployee.completed_at.is_(None)).order_by(SyncIncompleteEmployee.id)).all()


def complete_incomplete_employee(db, *, employee_uid, position, basic_salary, daily_hours, completed_by, now=None):
    """Make an incomplete employee a normal active one. Caller owns the transaction. Raises IncompleteEmployeeError."""
    if not isinstance(position, str) or not position.strip():
        raise IncompleteEmployeeError("position_required")
    if not isinstance(basic_salary, Decimal) or not basic_salary.is_finite() or basic_salary <= 0:
        raise IncompleteEmployeeError("salary_must_be_above_zero")
    if not isinstance(daily_hours, Decimal) or not daily_hours.is_finite() or not Decimal(0) < daily_hours <= Decimal(24):
        raise IncompleteEmployeeError("hours_invalid")
    if not isinstance(completed_by, str) or not completed_by.strip():
        raise IncompleteEmployeeError("administrator_required")
    alert = db.scalar(select(SyncIncompleteEmployee).where(
        SyncIncompleteEmployee.employee_uid == employee_uid, SyncIncompleteEmployee.completed_at.is_(None)).with_for_update())
    employee = db.scalar(select(Employee).where(Employee.sync_uid == employee_uid).with_for_update())
    if alert is None or employee is None or employee.status != INCOMPLETE:
        raise IncompleteEmployeeError("not_waiting_for_completion")
    employee.position, employee.basic_salary, employee.daily_hours = position.strip(), basic_salary, daily_hours
    employee.status = "active"
    alert.completed_at, alert.completed_by = now or datetime.now(timezone.utc), completed_by.strip()
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=employee.hire_date,
                                 start_reason="Initial employment"))
    db.add(AuditLog(actor=completed_by.strip(), action="employee_completed_after_device_creation", entity_type="employee",
                    entity_id=str(employee.id), old_value=f"status={INCOMPLETE}",
                    new_value=f"status=active; position={employee.position}; daily_hours={daily_hours}",
                    reason="Administrator completed an employee created on a sync device"))
    db.flush()
    return employee

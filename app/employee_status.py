"""The status values an employee row may carry, and the refusal for anything else.

The column is a plain `String(20)` with no CHECK (`app/models.py:95`). A CHECK added to a live database would refuse rows
that already exist, so the allowed values are enforced where they are written instead (Main, 10 Dec 2026, 02:45).

Measured in the code: `active` (screens and the AI create path), `incomplete` (a device-created row not yet completed on
main, `app/sync_apply_writer.py:51`), `archived` (service period closed, `app/ai_agent.py:569`). Nothing else is read
anywhere, so anything else written by a device would put a row in a state no screen understands.
"""
from __future__ import annotations

EMPLOYEE_STATUSES = ("active", "incomplete", "archived")

UNKNOWN_STATUS_SENTENCE = (
    "حالة الموظف غير معروفة. القيم المسموحة: نشط، غير مكتمل، مؤرشف. صحّح الحالة ثم أعد المحاولة."
)


def check_employee_status(value: str) -> str:
    """Return the status when it is one the app knows, and refuse anything else by name."""
    if not isinstance(value, str) or value not in EMPLOYEE_STATUSES:
        raise ValueError(UNKNOWN_STATUS_SENTENCE)
    return value

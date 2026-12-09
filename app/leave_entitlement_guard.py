"""Annual-leave entitlement that waits for a manual confirmation before anyone uses it.

Main, 9 Dec 2026: the two leave-law flags on the employee file (`disability_category`, `hazardous_work`) may raise or
change the statutory annual-leave entitlement, and a legal review is under way (Egyptian law 12/2003 was replaced by
a law in force from 31 August 2025). Until that review lands, the system must not grant or refuse silently: an
employee carrying either flag gets a visible notice on the entitlement screen, and the entitlement numbers themselves
are left exactly as they are.
"""

NOTICE = "استحقاق الإجازة لهذا الموظف يحتاج تأكيد يدوي قبل الاستخدام"


def needs_manual_confirmation(employee) -> bool:
    """True when the employee carries a leave-law flag, so the screen must ask for a manual confirmation."""
    return bool(getattr(employee, "disability_category", False) or getattr(employee, "hazardous_work", False))

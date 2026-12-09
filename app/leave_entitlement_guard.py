"""Annual-leave entitlement that waits for a manual confirmation before anyone uses it.

Main, 9 Dec 2026, after the legal review: Egyptian law 14/2025, article 124, in force from 1 September 2025, gives
45 days to persons with disabilities and dwarfs as a category of its own, so that flag now grants the entitlement and
the screens no longer question it. The seven days for hazardous, harmful or remote work are not automatic: decree
49/2026 lists the sectors and hotels are not among them. An employee carrying that flag keeps a visible notice, and
the system neither grants nor refuses the seven days silently.
"""

NOTICE = "استحقاق الإجازة لهذا الموظف يحتاج تأكيد يدوي قبل الاستخدام"


def needs_manual_confirmation(employee) -> bool:
    """True when the employee's entitlement needs a manual confirmation before it is used.

    Only the hazardous-work flag now (Main, 9 Dec 2026): the disability flag grants the 45-day category of article 124
    on its own, so its entitlement is settled by the law and the screen no longer questions it. The seven days for
    hazardous, harmful or remote work stay non-automatic - decree 49/2026 lists the sectors and hotels are not among
    them - so that case keeps asking.
    """
    return bool(getattr(employee, "hazardous_work", False))

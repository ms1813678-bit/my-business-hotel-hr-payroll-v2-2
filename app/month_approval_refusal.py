"""Where HR has to go when a month refuses to be approved.

The month approval answered every refusal with a sentence on a bare error page, so HR read "the month has days that are
not approved" with no way to reach them except by remembering the screen (Main, 11 Dec 2026). Each refusal that has a
place to fix it now carries that place, and the error page offers it as a link.
"""

MONTH_APPROVAL_ACTIONS = {
    'attendance_month_has_unapproved_daily_records': (
        '/attendance/review', 'مراجعة الأيام غير المعتمدة'),
    'attendance_month_has_unresolved_import_issues': (
        '/attendance/import', 'مراجعة مشاكل الاستيراد'),
    'attendance_month_sources_incomplete': (
        '/attendance/import', 'استيراد ملفَي الشهر'),
    'attendance_month_source_batch_not_ready_for_approval': (
        '/attendance/import', 'إتمام استيراد ملفَي الشهر'),
}


def month_approval_action(exc) -> tuple[str, str] | None:
    """The path and label that fix a refused month approval, or None when the refusal has no screen to send to."""
    code = str(exc).strip().split(':', 1)[0]
    return MONTH_APPROVAL_ACTIONS.get(code)

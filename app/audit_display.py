"""Arabic display labels for audit log action and entity codes.




The stored codes stay unchanged; this map is presentation-only, exactly like
the report enum display maps. Unknown codes fall back to the raw value.
"""

STATUS_LABELS_AR = {
    "empty_month_sheet_exported": "تصدير جدول الأمن الشهري",   # new_value of schedule_security_month_exported
    "active": "نشط",
    "archived": "مؤرشف",
    "incomplete": "غير مكتمل",
    "approved": "معتمد",
    "applied": "مطبق",
    "cancelled": "ملغى",
    "canceled": "ملغى",
    "closed": "مغلق",
    "confirmed": "مؤكد",
    "declined": "مرفوض",
    "deducted": "مخصوم",
    "draft": "مسودة",
    "failed": "فاشلة",
    "imported": "مستوردة",
    "needs_review": "تحتاج مراجعة",
    "open": "مفتوح",
    "paid": "مدفوع",
    "viewed": "تم الاطلاع",
    "parsed": "مقروءة",
    "ready_for_review": "جاهزة للاعتماد",
    "under_review": "قيد المراجعة",
    "partially_paid": "مدفوع جزئيًا",
    "pending": "معلق",
    "rejected": "مرفوض",
    "reopened": "معاد فتحه",
    "scheduled": "مجدول",
    "success": "ناجحة",
    "deleted": "محذوفة",
    "unpaid": "غير مدفوع",
    "opening": "رصيد افتتاحي",
    "adjustment": "تسوية",
    "leave_use": "استهلاك إجازة",
    "leave_reversal": "استرجاع إجازة",
}

ACTION_LABELS = {
    "admin_password_changed": "تغيير كلمة مرور المسؤول",
    "work_start_receipt_downloaded": "تنزيل إيصال استلام عمل",
    "sync_device_repaired": "إعادة ربط جهاز المزامنة",
    "sync_device_repair_requested": "طلب إعادة ربط جهاز المزامنة",
    "sync_device_repair_approved": "الموافقة على إعادة ربط جهاز المزامنة",
    "sync_device_repair_rejected": "رفض إعادة ربط جهاز المزامنة",
    "sync_push_refused_after_restore": "رفض دفعة من جهاز بعد استرجاع نسخة",
    "sync_refused_push_reviewed": "تأكيد إدخال تعديلات جهاز مرفوض يدويا",
    "sync_now_pressed": "ضغط زر المزامنة الآن",
    "sync_scope_changed": "تغيّر نطاق المزامنة",
    "sync_scope_refresh_pressed": "طلب تحديث نطاق المزامنة",
    "sync_scope_refreshed": "تحديث نطاق المزامنة",
    "direct_print": "طباعة مباشرة لمستند",
    "sync_device_rebaseline_asked": "طلب جهاز المزامنة إعادة تأسيس بعد استرجاع",
    "login_lockout": "قفل الدخول بعد محاولات غير صحيحة",
    "login_repeated_failures": "محاولات دخول فاشلة متكررة",
    "experience_certificate_issued": "إصدار شهادة خبرة",
    "salary_certificate_issued": "إصدار شهادة راتب",
    "advance_approved": "اعتماد سلفة",
    "advance_paid": "صرف سلفة",
    "advance_rejected": "رفض سلفة",
    "advance_requested": "طلب سلفة",
    "advance_submission_accepted": "قبول تقديم سلفة",
    "ai_command_approved": "اعتماد أمر مساعد الذكاء الاصطناعي",
    "ai_command_executed": "تنفيذ أمر مساعد الذكاء الاصطناعي",
    "ai_command_expired": "انتهاء صلاحية أمر مساعد الذكاء الاصطناعي",
    "ai_command_failed": "فشل أمر مساعد الذكاء الاصطناعي",
    "ai_command_invalidated": "إبطال أمر مساعد الذكاء الاصطناعي",
    "ai_command_proposed": "اقتراح أمر مساعد الذكاء الاصطناعي",
    "ai_command_rejected": "رفض أمر مساعد الذكاء الاصطناعي",
    "ai_draft_leave_deleted": "حذف مسودة إجازة من مساعد الذكاء الاصطناعي",
    "ai_leave_record_created": "تسجيل إجازة بواسطة مساعد الذكاء الاصطناعي",
    "attendance_day_approved": "اعتماد يوم حضور",
    "attendance_rest_day_approved": "اعتماد يوم راحة",
    "attendance_matching_bulk_approved": "اعتماد كل أيام الحضور الجاهزة",
    "attendance_day_proposed": "اقتراح يوم حضور",
    "attendance_import_batch_replaced": "استبدال دفعة استيراد حضور",
    "attendance_import_created": "إنشاء استيراد حضور",
    "attendance_import_unknown_employee_resolved": "حل موظف غير معروف في الاستيراد",
    "attendance_manual_entry_created": "إدخال حضور يدوي",
    "attendance_month_approved": "اعتماد شهر حضور",
    "attendance_month_reconciliation_created": "إنشاء مطابقة حضور شهرية",
    "backup_restore_rolled_back": "التراجع عن استعادة نسخة",
    "backup_restored": "استعادة نسخة احتياطية",
    "branch_created": "إضافة فرع",
    "branch_updated": "تعديل فرع",
    "department_created": "إضافة قسم",
    "department_updated": "تعديل قسم",
    "employee_action_acknowledgement_recorded": "تسجيل إقرار موظف بإجراء",
    "employee_archived": "أرشفة موظف",
    "employee_archived_by_ai": "أرشفة موظف بواسطة مساعد الذكاء الاصطناعي",
    "employee_created": "إضافة موظف",
    "employee_created_by_ai": "إضافة موظف بواسطة مساعد الذكاء الاصطناعي",
    "employee_data_change_requested": "طلب تصحيح بيانات موظف",
    "employee_rehired": "إعادة توظيف موظف",
    "employee_rehired_by_ai": "إعادة توظيف موظف بواسطة مساعد الذكاء الاصطناعي",
    "employee_transferred": "نقل موظف",
    "employee_transferred_by_ai": "نقل موظف بواسطة مساعد الذكاء الاصطناعي",
    "employee_updated": "تعديل بيانات موظف",
    "employee_updated_by_ai": "تعديل موظف بواسطة مساعد الذكاء الاصطناعي",
    "leave_balance_opening": "رصيد إجازات افتتاحي",
    "leave_balance_adjustment": "تسوية رصيد إجازات",
    "leave_balance_leave_use": "خصم استخدام إجازة من الرصيد",
    "leave_balance_leave_reversal": "رد خصم إجازة للرصيد",
    "leave_cancelled": "إلغاء إجازة",
    "leave_confirmed": "تأكيد إجازة",
    "leave_record_created": "تسجيل إجازة",
    "leave_type_created": "إضافة نوع إجازة",
    "overtime_approved": "تم اعتماد ساعات الوقت الإضافي",
    "payroll_item_updated": "تعديل بند راتب",
    "payroll_item_identity_refreshed": "تحديث المسمى والقسم في بند الراتب عند الاعتماد",
    "payroll_payment_corrected": "تصحيح دفعة راتب",
    "payroll_payment_recorded": "تسجيل دفعة راتب",
    "payroll_payment_rounding_settled": "تسوية فرق تقريب في دفعة راتب",
    "advance_difference_credited_to_balance": "فرق قسط السلفة رجع على رصيد السلفة",
    "payroll_advance_excess_reward_drafted": "زيادة سداد سلفة اتحولت لمكافأة مسودة",
    "absence_leave_conflict_reviewed": "مراجعة تعارض غياب مع إجازة مدفوعة",
    "account_activated": "إعادة تفعيل حساب دخول",
    "account_created": "إنشاء حساب دخول",
    "account_deactivated": "تعطيل حساب دخول",
    "account_password_reset": "إعادة تعيين كلمة مرور حساب دخول",
    "recovery_codes_generated": "إنشاء رموز استعادة مدير الموارد البشرية",
    "admin_password_recovered": "استعادة كلمة مرور مدير الموارد البشرية برمز استعادة",
    "recovery_lockout": "إيقاف الاستعادة مؤقتًا بعد كثرة المحاولات",
    "session_ended": "إنهاء جلسة دخول",
    "restore_credentials_carried_over": "الاحتفاظ ببيانات الاعتماد الحالية بعد الاسترجاع",
    "post_restore_passphrase_verified": "التحقق من كلمة مرور النسخ الاحتياطية بعد الاسترجاع",
    "reauth_lockout": "إيقاف إثبات الهوية مؤقتًا بعد كثرة المحاولات",
    "payroll_run_approved": "اعتماد مسير رواتب",
    "payroll_run_closed": "إغلاق مسير رواتب",
    "payroll_run_created": "إنشاء مسير رواتب",
    "payroll_threeway_acknowledged": "إقرار مراجعة المصادر الثلاثة",
    "payroll_run_reopened": "إعادة فتح مسير رواتب",
    "reward_approved": "اعتماد مكافأة",
    "reward_cancelled": "إلغاء مكافأة",
    "reward_created": "تسجيل مكافأة",
    "sanction_approved": "اعتماد جزاء",
    "sanction_cancelled": "إلغاء جزاء",
    "sanction_created": "تسجيل جزاء",
    "security_roster_day_approved": "اعتماد يوم جدول أمن",
    "schedule_security_month_exported": "تصدير جدول الأمن الشهري",
    "threeway_review_run": "تشغيل مراجعة المصادر الثلاثة",
    "threeway_review_listed": "إدراج يوم للمراجعة",
    "threeway_review_passed": "اعتماد بند من المراجعة",
}

ENTITY_LABELS = {
    "admin_account": "حساب المسؤول",
    "advance_request": "طلب سلفة",
    "advance_submission": "تقديم سلفة",
    "ai_command": "أمر مساعد الذكاء الاصطناعي",
    "attendance_daily_record": "سجل حضور يومي",
    "attendance_import_batch": "دفعة استيراد حضور",
    "attendance_import_issue": "مشكلة استيراد حضور",
    "attendance_month": "شهر حضور",
    "backup_archive": "أرشيف نسخة احتياطية",
    "backup_run": "عملية نسخ احتياطي",
    "branch": "فرع",
    "department": "قسم",
    "employee": "موظف",
    "employee_data_change_request": "طلب تصحيح بيانات",
    "employee_leave_balance": "رصيد إجازات",
    "leave_record": "سجل إجازة",
    "leave_type": "نوع إجازة",
    "payroll_item": "بند راتب",
    "payroll_payment": "دفعة راتب",
    "payroll_run": "مسير رواتب",
    "security_roster": "جدول أمن",
    "schedule_security_month": "جدول أمن شهري",
    "staff_action": "إجراء موظف",
}


def action_label(code: str) -> str:
    return ACTION_LABELS.get(code, code)


def entity_label(code: str) -> str:
    return ENTITY_LABELS.get(code, code)


# --- Audit detail payload label localization -------------------------------
# Stored audit old_value/new_value payloads often look like
# "code=EMP-001; full_name=...; department_id=2". The stored payload is never
# rewritten; at render time we swap only known field keys for their localized
# labels, preserving values and any unknown payload text byte-for-byte.

import re as _re

from app.i18n import translate_text as _translate_text
from app.validation_labels import FIELD_LABELS_AR as _FIELD_LABELS_AR

_KEY_AT_SEGMENT_START = _re.compile(r"(^|;\s*)([A-Za-z_][A-Za-z0-9_]*)=")


def detail_label(value: str, language: str) -> str:
    """Localize known field keys inside an audit payload; preserve the rest."""
    if not value:
        return value
    # Bare status transitions (old_value/new_value like "draft") localize too.
    status_ar = STATUS_LABELS_AR.get(value.strip())
    if status_ar is not None:
        return _translate_text(status_ar, language)
    # Leave-record payloads "YYYY-MM-DD|YYYY-MM-DD|days" render as a readable
    # event line; unknown pipe payloads fall through untouched.
    pipe = _re.fullmatch(r"(?P<d1>\d{4}-\d{2}-\d{2})\|(?P<d2>\d{4}-\d{2}-\d{2})\|(?P<days>[\d.]+)", value.strip())
    if pipe is not None:
        fmt = lambda iso: f"{iso[8:10]}/{iso[5:7]}/{iso[0:4]}"
        template = _translate_text("من {d1} إلى {d2} · عدد الأيام: {days}", language)
        return template.format(d1=fmt(pipe.group("d1")), d2=fmt(pipe.group("d2")), days=pipe.group("days"))

    def _replace(match):
        prefix, key = match.group(1), match.group(2)
        label_ar = _FIELD_LABELS_AR.get(key)
        if label_ar is None:
            return match.group(0)
        return f"{prefix}{_translate_text(label_ar, language)}="

    labeled = _KEY_AT_SEGMENT_START.sub(_replace, value)
    # Missing values stored as Python None render as a dash, not "None".
    return _re.sub(r"=None(?=\s*(;|$))", "=\u2014", labeled)


# --- App-generated audit reason localization -------------------------------
# Maps (action, exact reason) pairs the application itself writes to their
# Arabic source text. Reasons outside this map (user-typed notes, historical
# payloads, AI-supplied reasons) render verbatim: the (action, reason) pair is
# the discriminator, so a coincidental user phrase is never "translated".

REASON_LABELS_AR = {
    # The three stored reason codes below reach the audit screen through this map. They printed raw in all three
    # languages because they are written as `reason=` by helpers, which the old gate never scanned.
    ("sync_scope_changed", "permission_definition_changed"): "تغيّرت تعريفات الصلاحيات",
    ("sync_scope_refreshed", "full_refresh_requested"): "طُلب تحديث كامل للبيانات",
    ("sync_pull_main_value_overwrote_device", "main_is_reference"): "الجهاز الرئيسي هو المرجع، فحلّت قيمته محل قيمة الجهاز",
    ("advance_paid", "Payment confirmed by HR administrator."): "تم تأكيد الصرف بواسطة مسؤول الموارد البشرية.",
    ("advance_requested", "Idempotency key for the advance request form."): "مفتاح منع التكرار لنموذج طلب السلفة.",
    ("advance_submission_accepted", "Idempotency key for the advance request form."): "مفتاح منع التكرار لنموذج طلب السلفة.",
    ("attendance_day_proposed", "Attendance reconciliation proposal saved for HR review; not approved"): "حفظ اقتراح مطابقة الحضور لمراجعة الموارد البشرية؛ غير معتمد",
    ("attendance_import_batch_replaced", "HR replaced an unresolved source import before monthly reconciliation"): "استبدل مسؤول الموارد البشرية استيرادًا غير محسوم قبل المطابقة الشهرية",
    ("attendance_import_created", "Imported attendance evidence; pending reconciliation and HR review"): "دليل حضور مستورد؛ بانتظار المطابقة ومراجعة الموارد البشرية",
    ("attendance_import_unknown_employee_resolved", "HR explicitly matched an unknown source identity; raw source values retained"): "طابق مسؤول الموارد البشرية هوية مصدرية غير معروفة يدويًا؛ القيم المصدرية الخام محفوظة",
    ("attendance_month_reconciliation_created", "Monthly attendance reconciliation created; pending HR review and approval"): "أُنشئت مطابقة حضور شهرية؛ بانتظار مراجعة واعتماد الموارد البشرية",
    ("branch_created", "Branch created by HR"): "أُنشئ الفرع بواسطة الموارد البشرية",
    ("branch_updated", "Branch settings updated"): "عُدلت إعدادات الفرع",
    ("department_created", "Department created by HR"): "أُنشئ القسم بواسطة الموارد البشرية",
    ("department_updated", "Department settings updated"): "عُدلت إعدادات القسم",
    ("employee_created", "Initial employee record created"): "أُنشئ سجل الموظف المبدئي",
    ("leave_type_created", "Created by HR administrator"): "أُنشئ بواسطة مسؤول الموارد البشرية",
    ("overtime_approved", "HR administrator approved overtime."): "اعتمد مسؤول الموارد البشرية ساعات الوقت الإضافي.",
    ("payroll_item_updated", "HR administrator edited payroll values."): "عدّل مسؤول الموارد البشرية قيم الرواتب.",
    ("absence_leave_conflict_reviewed", "HR reviewed absence deduction against confirmed paid leave."): "راجع مسؤول الموارد البشرية خصم الغياب مقابل إجازة مدفوعة مؤكدة.",
    ("payroll_run_approved", "HR administrator approved payroll after review."): "اعتمد مسؤول الموارد البشرية الرواتب بعد المراجعة.",
    ("payroll_item_identity_refreshed",
     "Position and department follow the employee up to approval, which freezes them (10 Dec 2026)."):
        "المسمى الوظيفي والقسم بيتابعوا الموظف لحد الاعتماد، وبيتجمّدوا ساعتها.",
    # The sentence HR stored before 10 Dec 2026 named the coordinating agent in the date bracket. The writer stopped
    # writing that text on 10 Dec, but every audit row written before then still carries it, and a stored reason with no
    # entry here prints in English on the Arabic screen. Both spellings stay mapped to the same Arabic sentence.
    # The older spelling is a stored VALUE, not a relay phrase in a comment: the stripper leaves string literals alone,
    # so this key is the record of what the database holds, and dropping it is what would break the Arabic screen.
    ("payroll_item_identity_refreshed",
     "Position and department follow the employee up to approval, which freezes them (Main, 10 Dec 2026)."):
        "المسمى الوظيفي والقسم بيتابعوا الموظف لحد الاعتماد، وبيتجمّدوا ساعتها.",
    ("payroll_run_closed", "Payroll period closed after approval."): "أُغلقت فترة الرواتب بعد الاعتماد.",
    ("payroll_run_created", "Created after approved attendance for the exact month."): "أُنشئ بعد حضور معتمد للشهر نفسه.",
    ("attendance_rest_day_approved", "HR approved a matching rest day: the three sources agreed, the day carries no punch, and no clock time or worked minute is recorded."): "اعتمد مسؤول الموارد البشرية يوم راحة مطابقًا: المصادر الثلاثة متطابقة، ولا بصمة على اليوم، ولم يُسجل وقت ولا دقائق عمل.",
    ("payroll_threeway_acknowledged", "HR administrator acknowledged the open three-source review items for this month before creating the run."): "أقر مسؤول الموارد البشرية ببنود مراجعة المصادر الثلاثة المفتوحة لهذا الشهر قبل إنشاء المسير.",
    ("security_roster_day_approved", "Administrator confirmed reviewed security roster day"): "أكد المسؤول مراجعة يوم جدول الأمن",
    ("ai_command_approved", "موافقة صريحة من مسؤول الموارد البشرية."): "موافقة صريحة من مسؤول الموارد البشرية.",
    ("ai_command_expired", "انتهت صلاحية طلب الموافقة."): "انتهت صلاحية طلب الموافقة.",
    ("ai_command_invalidated", "تغيرت بيانات السجل بعد عرض المعاينة وقبل التأكيد."): "تغيرت بيانات السجل بعد عرض المعاينة وقبل التأكيد.",
    ("ai_command_invalidated", "خطة التنفيذ المخزنة غير صالحة أو لم تعد مطابقة للخطة المعروضة."): "خطة التنفيذ المخزنة غير صالحة أو لم تعد مطابقة للخطة المعروضة.",
    ("employee_action_acknowledgement_recorded", "HR recorded that the employee viewed the notice."): "سجلت الموارد البشرية أن الموظف اطلع على الإخطار.",
}


# Pattern reasons carry a runtime value, so exact match cannot cover them.
_REASON_PATTERNS = [
    ("login_lockout", _re.compile(r"^(?P<n>\d+) failed login attempts$"), "{n} محاولة دخول فاشلة"),
    ("login_repeated_failures", _re.compile(r"^(?P<n>\d+) failed login attempts$"),
     "{n} محاولة دخول فاشلة متكررة"),
    ("backup_restore_rolled_back",
     _re.compile(r"^Restore failed and previous database was restored: (?P<suffix>.*)$"),
     "فشلت الاستعادة وأُعيدت قاعدة البيانات السابقة: {suffix}"),
    ("leave_balance_leave_use",
     _re.compile(r"^Confirmed leave record #(?P<n>\d+)$"),
     "تأكيد سجل الإجازة رقم {n}"),
    ("leave_balance_leave_reversal",
     _re.compile(r"^Cancellation of leave record #(?P<n>\d+): (?P<suffix>.*)$"),
     "إلغاء سجل الإجازة رقم {n}: {suffix}"),
    # A rounding settlement says which way the half pound went: paid above the stored remainder, or left unpaid.
    # Both used to print one English sentence with no direction (Muse's review of d8f8ab6, 9 Dec 2026).
    ("payroll_payment_rounding_settled",
     _re.compile(r"^printed net (?P<p>[\d.]+) settled a stored remainder of (?P<r>[\d.]+): "
                 r"(?P<d>[\d.]+) paid above it$"),
     "صافي المطبوع {p} سدّد باقيًا مخزّنًا قدره {r}: {d} دُفعت زيادة عليه"),
    ("payroll_payment_rounding_settled",
     _re.compile(r"^printed net (?P<p>[\d.]+) settled a stored remainder of (?P<r>[\d.]+): "
                 r"(?P<d>[\d.]+) left unpaid$"),
     "صافي المطبوع {p} سدّد باقيًا مخزّنًا قدره {r}: {d} تُركت غير مدفوعة"),
]


def _pattern_reason_ar(action: str, reason: str):
    for expected_action, pattern, template_ar in _REASON_PATTERNS:
        if action != expected_action:
            continue
        match = pattern.match(reason)
        if match:
            return template_ar, match.groupdict()
    return None


_STORED_CODE = _re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)+$")


def reason_label(action: str, reason: str, language: str) -> str:
    """Localize known app-generated reasons; preserve all other payloads."""
    if not reason:
        return reason
    label_ar = REASON_LABELS_AR.get((action, reason))
    if label_ar is not None:
        return _translate_text(label_ar, language)
    patterned = _pattern_reason_ar(action, reason)
    if patterned is not None:
        template_ar, values = patterned
        return _translate_text(template_ar, language).format(**values)
    # A stored code whose action does not match the pair the map expects still reaches the screen as a code. The
    # screen has a label for it, so print the label: a row written by an older build is not a reason to show the
    # manager a token. Only snake_case codes are touched; a typed note stays verbatim.
    if _STORED_CODE.match(reason.strip()):
        code_label_ar = ACTION_LABELS.get(reason.strip())
        if code_label_ar is not None:
            return _translate_text(code_label_ar, language)
    return reason


# --- System-generated workflow reasons (balance history, employee changes) ---
# Constant prefixes localize; record numbers and user/technical suffixes stay.
_SYSTEM_REASON_EXACT = {
    "Initial employment": "التعيين المبدئي",
}

_SYSTEM_REASON_PATTERNS = [
    (_re.compile(r"^Confirmed leave record #(?P<n>\d+)$"),
     "تأكيد سجل الإجازة رقم {n}"),
    (_re.compile(r"^Cancellation of leave record #(?P<n>\d+): (?P<suffix>.*)$"),
     "إلغاء سجل الإجازة رقم {n}: {suffix}"),
    (_re.compile(r"^Approved request #(?P<n>\d+): (?P<suffix>.*)$"),
     "اعتماد الطلب رقم {n}: {suffix}"),
    # Manual HR opening: the prefix is constant and the note the HR user typed follows it. The note is the user's own
    # words and stays as typed; only the prefix localizes. Before this the Arabic page printed the English prefix.
    (_re.compile(r"^Manual HR opening: (?P<suffix>.+)$"),
     "أرصدة افتتاحية يدوية: {suffix}"),
]


def system_reason(value: str, language: str) -> str:
    """Localize known system-generated workflow reasons; preserve all else."""
    if not value:
        return value
    label_ar = _SYSTEM_REASON_EXACT.get(value)
    if label_ar is not None:
        return _translate_text(label_ar, language)
    for pattern, template_ar in _SYSTEM_REASON_PATTERNS:
        match = pattern.match(value)
        if match:
            return _translate_text(template_ar, language).format(**match.groupdict())
    return value

# The audit action and sync conflict labels that had no Arabic label at all. One block because they share one reason:
# a stored code reaches the audit screen through ACTION_LABELS, and a code with no label prints as the code itself
ACTION_LABELS.update({
    # The three sync reason codes below also live in REASON_LABELS_AR as the second half of an (action, reason)
    # pair. A row written by an older build, or by a path that stores a different action, missed that pair and
    # printed the raw code in all three languages on /settings/audit.
    'main_is_reference': 'الجهاز الرئيسي هو المرجع، فحلّت قيمته محل قيمة الجهاز',
    'permission_definition_changed': 'تغيّرت تعريفات الصلاحيات',
    'full_refresh_requested': 'طُلب تحديث كامل للبيانات',
    'absence_day_weight_set': 'تحديد وزن يوم غياب',
    'account_reenabled_with_reset': 'إعادة تفعيل حساب مع إعادة تعيين بيانات الدخول',
    'advance_cap_exception': 'استثناء من حد السلفة',
    'advance_cap_exception_cleared': 'إلغاء استثناء حد السلفة',
    'advance_cap_exception_not_needed': 'استثناء حد السلفة لم يعد مطلوباً',
    'advance_cap_exception_over_changed': 'تعديل مبلغ استثناء حد السلفة',
    'advance_form_printed': 'طبع نموذج سلفة',
    'advance_installment_month_moved': 'نقل شهر قسط سلفة',
    'advance_policy_changed': 'تعديل سياسة السلف',
    'advance_window_exception': 'استثناء من فترة السلفة',
    'advance_window_exception_not_needed': 'استثناء فترة السلفة لم يعد مطلوباً',
    'article_125_warning': 'تنبيه بشأن المادة 125 من قانون العمل',
    'attendance_day_shift_followed_approval': 'يوم حضور تبع وردية معتمدة',
    'attendance_evidence_registered_pending': 'تسجيل إثبات حضور بانتظار المراجعة',
    'attendance_evidence_review_prepared': 'تجهيز مراجعة إثبات الحضور',
    'attendance_excel_only_cleared': 'إلغاء تحديد Excel فقط',
    'attendance_excel_only_set': 'تحديد Excel فقط',
    'clearance_printed_with_difference': 'طبع مخالصة مع فرق',
    'department_file_auto_handled': 'معالجة ملف القسم تلقائياً',
    'department_file_imported': 'استيراد ملف القسم',
    'department_file_review_resolved': 'حسم مراجعة ملف القسم',
    'department_fingerprint_review_prepared': 'تجهيز مراجعة بصمة القسم',
    'department_mismatch_review_listed': 'إدراج اختلاف قسم للمراجعة',
    'employee_completed_after_device_creation': 'استكمال بيانات موظف أُنشئ من الجهاز',
    'employee_created_from_device': 'إنشاء موظف من الجهاز',
    'employee_debt_created': 'تسجيل مديونية موظف',
    'employee_debt_payment': 'سداد مديونية موظف',
    'employee_debt_removed_on_reopen': 'حذف مديونية عند إعادة الفتح',
    'employee_debt_repayment_plan': 'خطة سداد مديونية موظف',
    'employee_submission_accepted': 'قبول طلب موظف',
    'insurance_entry_recorded': 'تسجيل مدة تأمينية',
    'lateness_permission_assigned': 'منح إذن تأخير',
    'lateness_permission_removed': 'إلغاء إذن تأخير',
    'lateness_waiver_day': 'إعفاء تأخير ليوم',
    'lateness_waiver_month': 'إعفاء تأخير لشهر',
    'lateness_waiver_removed': 'إلغاء إعفاء تأخير',
    'leave_annual_released': 'تحرير رصيد الإجازة السنوية',
    'leave_annual_settled': 'تسوية رصيد الإجازة السنوية',
    'leave_carry_allocated': 'تخصيص الرصيد المُرحَّل',
    'leave_carry_consumed': 'خصم من الرصيد المُرحَّل',
    'leave_carry_expired': 'انتهاء الرصيد المُرحَّل',
    'leave_cash_out_applied': 'صرف رصيد إجازات نقداً',
    'leave_closed_month_adjusted': 'تعديل شهر إجازات مغلق',
    'leave_exact_manual_adjustment': 'تسوية يدوية دقيقة للرصيد',
    'leave_grant_reversed': 'عكس منحة إجازة',
    'leave_historical_evidence_prepared': 'تجهيز إثبات تاريخي للإجازات',
    'leave_month_corrected': 'تصحيح شهر إجازات',
    'leave_month_earned': 'استحقاق شهري للإجازة',
    'leave_opening_applied': 'اعتماد الأرصدة الافتتاحية',
    'leave_opening_rebound': 'إعادة ربط الأرصدة الافتتاحية',
    'leave_opening_source_confirmed': 'تأكيد مصدر الأرصدة الافتتاحية',
    'leave_overdraft_approved': 'الموافقة على خصم يتجاوز الرصيد',
    # A retroactive entry whose moved dates collide with another leave: it stays on its own dates and needs review.
    'leave_retroactive_dates_conflict': 'إجازة بأثر رجعي تواريخها بعد التحريك تتعارض مع إجازة أخرى',
    'leave_retroactive_cross_month_review': 'إجازة بأثر رجعي كانت بتعدّي حدود الشهر وتحتاج مراجعة',
    'leave_policy_version_saved': 'حفظ نسخة سياسة الإجازات',
    'leave_reconciliation_approved': 'اعتماد مطابقة الإجازات',
    'leave_reconciliation_assertions_recorded': 'تسجيل إقرارات مطابقة الإجازات',
    'leave_register_prepared': 'تجهيز سجل الإجازات',
    'leave_termination_annual_decision': 'قرار الرصيد السنوي عند إنهاء الخدمة',
    'leave_tier_recalc_accepted': 'قبول إعادة حساب فئات الإجازة',
    'leave_tier_recalc_rejected': 'رفض إعادة حساب فئات الإجازة',
    'leave_tier_recalc_batch_created': 'إنشاء دفعة إعادة حساب فئات الإجازة',
    'leave_type_names_completed': 'استكمال أسماء أنواع الإجازة',
    'leave_year_attributed': 'نسبة الشهر إلى سنة الإجازة',
    'leave_year_transition_recorded': 'تسجيل انتقال سنة الإجازة',
    'leave_zero_decided': 'قرار رصيد صفر',
    'manual_opening_group_prepared': 'تجهيز مجموعة أرصدة افتتاحية',
    'overtime_daily_monthly_reviewed': 'مراجعة الإجمالي الشهري للوقت الإضافي',
    'overtime_day_awarded': 'تسجيل أجر يوم وقت إضافي',
    'overtime_divisor_departments_saved': 'حفظ أقسام مقسِّم الوقت الإضافي',
    'payroll_advance_difference_carried': 'ترحيل فرق سلفة في المسير',
    'payroll_allowances_updated': 'تحديث بدلات المسير',
    'payroll_carried_sanction_collected': 'تحصيل جزاء مُرحَّل',
    'payroll_deduction_amount_changed': 'تعديل مبلغ خصم في المسير',
    'payroll_deduction_approved': 'اعتماد خصم في المسير',
    'payroll_deduction_decision_cleared': 'إلغاء قرار خصم في المسير',
    'payroll_draft_entries_refreshed': 'تحديث بنود مسودة المسير',
    'payroll_entry_not_applied': 'تعذّر تطبيق بند في المسير',
    'payroll_entry_waits_for_debt': 'بند ينتظر تسوية مديونية',
    'payroll_monthly_overtime_baseline_recovered': 'استرجاع أساس الوقت الإضافي الشهري',
    'payroll_monthly_overtime_reason_recorded': 'تسجيل سبب الإجمالي الشهري للوقت الإضافي',
    'payroll_monthly_overtime_snapshot': 'لقطة الإجمالي الشهري للوقت الإضافي',
    'payroll_monthly_overtime_unchanged': 'الإجمالي الشهري للوقت الإضافي لم يتغيّر',
    'payroll_monthly_overtime_within_attendance': 'الوقت الإضافي داخل حدود الحضور',
    'payroll_register_approved': 'اعتماد كشف الرواتب',
    'payroll_register_sent_to_finance': 'إرسال كشف الرواتب إلى المالية',
    'restore_resurrected_accounts_locked': 'قفل حسابات ظهرت بعد الاسترجاع — تُفتح يدوياً',
    'reviewed_return_registered': 'تسجيل عودة من إجازة',
    'schedule_week_returned': 'إرجاع أسبوع جدول الأمن',
    'staff_action_partly_settled_by_debt': 'تسوية جزئية لبند بواسطة مديونية',
    'staff_action_settled_by_debt': 'تسوية بند بواسطة مديونية',
    'sync_conflict_decision': 'قرار في تعارض مزامنة',
    'sync_device_id_in_use': 'معرّف الجهاز مستخدم بالفعل',
    'sync_ids_backfill': 'تعبئة معرّفات المزامنة',
    'sync_pairing_form_accepted': 'قبول نموذج ربط جهاز',
    'sync_pull_main_value_overwrote_device': 'استبدال قيمة الجهاز بقيمة الجهاز الرئيسي',
    'sync_pull_row_skipped': 'تخطي سجل عند سحب المزامنة',
    'sync_repair_required_after_restore': 'إصلاح المزامنة مطلوب بعد الاسترجاع',
    'synthetic_leave_month_closed': 'إقفال شهر إجازات اصطناعي',
    'synthetic_leave_transition': 'انتقال سنة إجازة اصطناعي',
    'synthetic_return_registered': 'تسجيل عودة اصطناعية',
    'telegram_alerts_chat_bound': 'ربط محادثة تنبيهات تيليجرام',
    'telegram_alerts_configured': 'ضبط تنبيهات تيليجرام',
    'telegram_bind_link_created': 'إنشاء رابط ربط تيليجرام',
    'same_field_changed': 'تغيّر الحقل نفسه بقيمتين مختلفتين: واحدة على هذا الجهاز وواحدة على الجهاز الرئيسي',
    'delete_against_edit': 'السجل حُذف على هذا الجهاز وعُدّل على الجهاز الرئيسي',
    'edit_on_deleted': 'تعديل على سجل محذوف',
    'create_on_deleted': 'إنشاء سجل يحمل مفتاح سجل محذوف',
    'unique_collision': 'قيمتان مختلفتان تحملان المعرّف الفريد نفسه',
    # Written by the cancellation work (10 Dec 2026): a reversal, a release and a cancelled run are now audit rows, and
    # an unlabelled code reaches /settings/audit as the code itself in all three languages (backend gate).
    'advance_payment_reversed': 'عكس سداد سلفة',
    'employee_debt_payment_reversed': 'عكس سداد مديونية موظف',
    'leave_cash_out_cancelled': 'إلغاء صرف رصيد إجازات نقداً',
    'leave_cash_out_reversal_needs_review': 'عكس صرف نقدي يحتاج مراجعة',
    'payroll_carry_in_released': 'إفراج عن خصم مرحّل',
    'payroll_carry_in_released_after_approval': 'إفراج عن خصم مرحّل بعد الاعتماد',
    'payroll_run_cancelled': 'إلغاء مسير رواتب',
})


# Values stored in a row that the owner reads as words: an advance is regular or in installments, a staff action is a
# sanction or a reward. The codes never reach the screen or the answer text.
TYPE_LABELS_AR = {"regular": "عادي", "installment": "أقساط"}
KIND_LABELS_AR = {"sanction": "جزاء", "reward": "مكافأة"}


def code_label(labels: dict, code, language: str = "ar") -> str:
    """One stored code as the owner reads it, in the request language; an unknown code stays as it is."""
    from app.i18n import translate_text
    if code is None or code == "":
        return ""
    return translate_text(labels.get(str(code), str(code)), language)


def status_label(code, language: str = "ar") -> str:
    return code_label(STATUS_LABELS_AR, code, language)

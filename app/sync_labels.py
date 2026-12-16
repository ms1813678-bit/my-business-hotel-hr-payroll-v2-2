"""Names for what a device sends, so a screen can name the record and field instead of printing a code."""

KIND_LABELS = {"employees": "موظف", "departments": "قسم", "leave_types": "نوع إجازة", "leave_records": "طلب إجازة",
               "salary_change_notices": "تعديل راتب"}
FIELD_LABELS = {"full_name": "الاسم", "start_date": "تاريخ البداية", "end_date": "تاريخ النهاية", "status": "الحالة",
                "name": "الاسم", "name_ar": "الاسم", "nationality": "الجنسية", "department_id": "القسم",
                "position": "الوظيفة", "national_id": "الرقم القومي", "passport_number": "رقم جواز السفر",
                "basic_salary": "الراتب الأساسي", "daily_hours": "ساعات العمل اليومية", "calendar_days": "عدد الأيام",
                "charged_days": "الأيام المحتسبة", "reason": "السبب"}


def record_label(entity, field):
    """'طلب إجازة - تاريخ البداية' when both are known; whatever part is known; None when nothing is."""
    kind = KIND_LABELS.get(entity or "")
    name = FIELD_LABELS.get(field or "")
    if kind and name:
        return f"{kind} - {name}"
    return kind or name

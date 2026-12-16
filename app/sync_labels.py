"""Names for what a device sends, so a screen names the record and field instead of printing a stored code.

The dictionaries hold the Arabic text (the administrator's screen prints it as it stands). A page in another language
gets each part translated through the catalog that already exists, part by part: the joined label is a string no catalog
entry matches, so translating it whole left Arabic inside an English sentence (16 Dec 2026).
"""

from app.i18n import translate_text

KIND_LABELS = {"employees": "موظف", "departments": "قسم", "leave_types": "نوع إجازة", "leave_records": "طلب إجازة",
               "salary_change_notices": "تعديل راتب"}
FIELD_LABELS = {"full_name": "الاسم", "start_date": "تاريخ البداية", "end_date": "تاريخ النهاية", "status": "الحالة",
                "name": "الاسم", "name_ar": "الاسم", "nationality": "الجنسية", "department_id": "القسم",
                "position": "الوظيفة", "national_id": "الرقم القومي", "passport_number": "رقم جواز السفر",
                "basic_salary": "الراتب الأساسي", "daily_hours": "ساعات العمل اليومية", "calendar_days": "عدد الأيام",
                "charged_days": "الأيام المحتسبة", "reason": "السبب", "birth_date": "تاريخ الميلاد",
                "prior_insurance_years": "سنوات التأمينات السابقة",
                "insurance_years_entered_on": "تاريخ إدخال سنوات التأمينات"}


def record_label(entity, field, language="ar"):
    """'طلب إجازة - الرقم القومي', each part in the page's language; whichever part is known; None when neither is."""
    parts = [text for text in (KIND_LABELS.get(entity or ""), FIELD_LABELS.get(field or "")) if text]
    if not parts:
        return None
    return " - ".join(translate_text(part, language or "ar") for part in parts)

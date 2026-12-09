"""What the sync screen says about a row this device could not use.

Main, 9 Dec 2026: the skipped-rows table printed the refusal code itself (`record_deleted_on_main`,
`parent_not_found`, `unsupported_row`...). The manager reads that screen; a code is not a sentence. Each code gets one
sentence in his language here, and the English and Chinese entries live in app/i18n.py keyed by the Arabic text, the
same way every other screen sentence is translated.
"""

SKIP_REASON_SENTENCES = {
    "field_not_synced": "هذا الحقل لا يُنقل بين الأجهزة، فتخطّاه هذا الجهاز.",
    "local_duplicate_in_use": "توجد بيانات على هذا الجهاز بنفس القيمة، فلم يُستبدل السجل تلقائيًا وهو ينتظر قرارك.",
    "new_record_incomplete": "وصل جزء من سجل جديد ولم تكتمل بياناته، فلم يُضَف.",
    "parent_not_found": "هذا السجل تابع لبيانات لم تصل إلى هذا الجهاز بعد، فلم يُضَف.",
    "record_deleted_on_main": "هذا السجل محذوف على الجهاز الرئيسي، فلم يُعَد إنشاؤه هنا.",
    "record_not_found": "هذا السجل غير موجود على هذا الجهاز، فلم يُطبَّق التغيير.",
    "record_split_across_pages": "بيانات هذا السجل وصلت موزّعة على أكثر من دفعة، وسيُعاد طلبها كاملة.",
    "reference_adoption_incomplete": "لم يتمكن هذا الجهاز من ربط السجل ببياناته المرجعية، وهو ينتظر قرارك.",
    "row_not_acceptable": "وصل صف بصيغة غير مفهومة، فلم يُطبَّق.",
    "unsupported_row": "نوع هذا الصف غير مدعوم على هذا الجهاز، فلم يُطبَّق.",
    "value_not_decodable": "قيمة في هذا الصف غير مفهومة على هذا الجهاز، فلم تُطبَّق.",
}

UNKNOWN_SKIP_REASON = "لم يُطبَّق هذا الصف على هذا الجهاز."


def skip_reason_sentence(code):
    """The manager's sentence for one refusal code. An unknown code says so without printing the code."""
    return SKIP_REASON_SENTENCES.get(code, UNKNOWN_SKIP_REASON)

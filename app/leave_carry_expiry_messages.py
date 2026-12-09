"""The sentence the hotel owner reads when the carry-expiry review refuses, and the engine's own text kept apart.

The engine's refusals (app/leave_carry_expiry.py) are English sentences written for a developer. Mo's rule is that a
screen message is written for the hotel owner and each page is pure in its language, so the English text is never pasted
onto the Arabic page: it is mapped here to an owner sentence, and the raw text goes to the log.

A refusal this table does not know returns None, and the caller keeps its blanket sentence: a new engine refusal shows
the owner something true but general, and the reviewer finds the exact check in the log. Pure module, no FastAPI.
"""

OWNER_MESSAGES = {
    'Grant has no recorded window end; needs HR review.':
        'المنحة دي مالها تاريخ نهاية مسجّل، فمش ممكن نحسب انتهاءها. سجّل تاريخ النهاية الأول وارجع للاستبعاد.',
    'Unallocated register usage could already consume this grant; reviewed source allocation required before expiry exclusion.':
        'فيه استعمال في سجل الحضور لسه مش متخصّص لمنحة. خصّصه من شاشة التخصيص الأول، وبعدين ارجع للاستبعاد.',
    'Complete employed-month usage coverage required through grant expiry.':
        'شهور الخدمة والاستعمال لحد تاريخ انتهاء المنحة مش كاملة. كمّلها الأول وبعدين ارجع للاستبعاد.',
    'Grant already has a recorded exclusion.':
        'المنحة دي اتستبعدت قبل كده، ومش بيتسجل الاستبعاد مرتين.',
    'Grant remains available; no early expiry or presumed erasure.':
        'المنحة لسه سارية، فمفيش انتهاء يستوجب استبعادها.',
    'No positive unconsumed expired grant remains to exclude.':
        'مفيش أيام متبقية من المنحة دي تستحق الاستبعاد.',
    'Unallocated later ledger may consume this grant; separate reviewed reconciliation required.':
        'فيه حركة في الدفتر بعد المنحة دي ممكن تكون استهلكتها. محتاجة مطابقة مراجَعة الأول.',
    'Annual grant cash proof missing.':
        'المنحة السنوية محتاجة إثبات الصرف النقدي قبل الاستبعاد.',
    'Current confirmed opening lineage required.':
        'مصدر الرصيد الافتتاحي المؤكَّد مش موجود. أكّد المصدر الأول وارجع للاستبعاد.',
    'Expired grant usage evidence changed.':
        'إثبات الاستعمال اتغيّر بعد المراجعة. راجع الشهور تاني قبل ما تستبعد.',
    'Relevant usage attribution changed.':
        'تخصيص الاستعمال اتغيّر بعد المراجعة. راجع التخصيص تاني قبل ما تستبعد.',
    'Grant-window monthly usage source changed.':
        'مصدر استعمال الشهور اتغيّر بعد المراجعة. راجع المصدر تاني قبل ما تستبعد.',
    'Unsupported grant recorded source version.':
        'مصدر المنحة المسجّل نسخة مش مدعومة. راجع المصدر مع HR.',
    'Actual own employee/type grant required.':
        'اختار منحة الموظف نفسه ونوع الإجازة الصح.',
    'Explicit expired grant, current review date and bounded reason required.':
        'اختار المنحة وتاريخ المراجعة واكتب سبب مراجَع.',
    'Clean expiry review transaction required.':
        'المراجعة لازم تبدأ من غير تعديلات معلّقة. أعد تحميل الصفحة وابدأ من جديد.',
    'Bounded canonical usage evidence required.':
        'إثبات الاستعمال أكبر من الحد المسموح. راجع الشهور على دفعات.',
    'Attribution review scope exceeded.':
        'نطاق مراجعة التخصيص أكبر من الحد المسموح. راجع الشهور على دفعات.',
    'Expired grant usage exceeds bounded scope.':
        'استعمال المنحة أكبر من الحد المسموح للمراجعة. راجع الشهور على دفعات.',
}


def owner_message(exc):
    """The sentence the hotel owner reads for a refusal, and whether it was recognised.

    The engine's own refusals are English and written for a developer, so they are never pasted onto an Arabic page
    (Mo's rule). A refusal this table does not know keeps the blanket sentence and its own text goes to the log, so the
    manager is never shown English and the reviewer can still find the exact check.
    """
    text = str(exc).strip() if exc is not None else ''
    return OWNER_MESSAGES.get(text), text



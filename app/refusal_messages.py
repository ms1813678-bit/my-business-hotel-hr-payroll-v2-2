"""Owner-facing sentences for the refusals a screen can hit, keyed by the engine's own refusal text.

A route that catches the refusal and redirects with one blanket sentence leaves the owner without the reason: he pressed
save, the screen said "could not save", and nothing said which field or which rule refused it («رسالة
ضايعة معناها الموظف مش فاهم ليه العملية رفضت»). The URL carries a short code, never a sentence, so a stored or shared
link stays readable and the catalog can translate it.

The engine text stays the source of truth: `owner_message` logs an unmapped refusal so a new rule cannot ship silently
without its sentence, and the caller falls back to the screen's existing blanket sentence.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# code, Arabic sentence. Written for the hotel owner: what happened, and what to do next.
_POLICY = {
    'Exact unique policy fields required.': (
        'fields', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.'),
    'Complete exact policy fields required.': (
        'fields', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.'),
    'Exact confirmation fields required.': (
        'fields', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.'),
    'Four-digit effective year or empty required.': (
        'year', 'سنة السريان لازم تكون أربعة أرقام، أو تسيبها فاضية.'),
    'Exact policy reference required.': (
        'reference', 'السياسة اللي بتحاول تعدّلها مش معروفة للنظام. افتح الصفحة من جديد.'),
    'Exact policy draft reference required.': (
        'reference', 'المسودة اللي بتحاول تعتمدها مش معروفة للنظام. افتح الصفحة من جديد.'),
    'Explicit true/false policy field required.': (
        'value', 'خانة من خانات السياسة وصلت بقيمة غير مفهومة. أعد تحميل الصفحة وحاول تاني.'),
    'Current confirmed annual basis is calendar.': (
        'basis', 'أساس سنة الإجازة المعتمد دلوقتي هو السنة الميلادية، ومينفعش يتغيّر من الشاشة دي.'),
    'Explicit cash basis required.': (
        'cash', 'اختر أساس الصرف النقدي صراحةً قبل الحفظ.'),
    'Bounded distinct positive integer alert thresholds required.': (
        'thresholds', 'حدود تنبيه المرض لازم تكون أرقام صحيحة موجبة ومختلفة عن بعضها.'),
    'Duplicate alert threshold.': (
        'thresholds', 'في حد تنبيه متكرر. كل حد لازم يكون مختلف عن اللي بعده.'),
    'Canonical draft policy required.': (
        'canonical', 'المسودة المحفوظة مش متطابقة مع صيغتها المعتمدة. أعد إنشاء المسودة من جديد.'),
    'Bounded review reason required.': (
        'reason', 'اكتب سبب التعديل، وبحد أقصى ألف حرف.'),
    'Current owner-bound policy preview required.': (
        'preview', 'المعاينة اللي بتوافق عليها مش النسخة الحالية. افتح المعاينة من جديد وراجعها.'),
    'Base policy changed.': (
        'base', 'السياسة الأساسية اتغيّرت بعد ما فتحت الشاشة. راجع النسخة الجديدة قبل الحفظ.'),
    'Malformed policy draft.': (
        'malformed', 'المسودة المحفوظة تالفة ومحتاجة إعادة إنشاء.'),
    'Explicit reviewed policy confirmation required.': (
        'confirm', 'الاعتماد محتاج مراجعة صريحة: افتح المسودة، راجعها، وبعدين اضغط تأكيد.'),
    'Saved policy mismatch.': (
        'mismatch', 'اللي اتحفظ مش مطابق للمعاينة، فما اتعتمدش حاجة. راجع النسخة المحفوظة.'),
    'Complete impact fields required.': (
        'fields', 'البيانات الجاية من شاشة الأثر مش كاملة. أعد تحميل الصفحة وحاول تاني.'),
    'Exact unique impact evidence required.': (
        'fields', 'البيانات الجاية من شاشة الأثر مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.'),
    'Unknown employed days prevent earned impact preview.': (
        'impact', 'فيه أيام عمل مش معروفة، فمش ممكن نحسب أثر السياسة. راجع أيام العمل الأول.'),

    'failed': ('failed', 'المعاينة مش اتعملت بسبب مشكلة في البيانات المحفوظة. أعد تحميل الصفحة، ولو تكرر راجع الأدمن.'),
    'Bounded explicit insurance required.': ('fields', 'البيانات الجاية من الشاشة مش كاملة أو فيها خانة زيادة. أعد تحميل الصفحة وحاول تاني.'),
    'Explicit bounded unique selections required.': ('fields', 'البيانات الجاية من الشاشة مش كاملة أو فيها خانة زيادة. أعد تحميل الصفحة وحاول تاني.'),
    'Bounded ledger evidence exceeded.': ('too_big', 'المراجعة أكبر من حد المعاينة. قلّل الفترة أو عدد الموظفين وحاول تاني.'),
    'Bounded service evidence exceeded.': ('too_big', 'المراجعة أكبر من حد المعاينة. قلّل الفترة أو عدد الموظفين وحاول تاني.'),
    'Canonical calendar date required.': ('date', 'التاريخ مش مظبوط. اختر تاريخ صحيح وحاول تاني.'),
    'Canonical month required.': ('month', 'الشهر مش مظبوط. اختر شهر صحيح وحاول تاني.'),
    'Canonical positive department required.': ('department', 'القسم المختار مش موجود. اختر قسم من القائمة.'),
    'Clean read-only transaction required.': ('busy', 'الشاشة مشغولة بتغيير تاني. استنى لحظة وحاول تاني.'),
    'Exact reviewed draft required.': ('draft', 'المسودة اللي بتراجعها مش موجودة أو اتغيّرت. افتح المسودة من جديد.'),
    'Exact selected sources required.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
    'Identical opening basis required.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
    'Identical policy-independent source evidence required.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
    'Identical selected employees required.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
    'Narrow source selection required.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
    'Selected baseline must equal draft base policy.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
    'Selected employee source unavailable.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
    'Resolved employee/department selection no longer matches.': ('source', 'مصادر الأرصدة اللي مختارة مش متطابقة أو مش متاحة. راجع اختيار المصدر وحاول تاني.'),
}

# The overtime day screen. Its blanket sentence named three reasons in one line ("the source changed, the review expired,
# or the data is incomplete"), so the owner could not tell which one refused him.
_OVERTIME = {
    'Missing item': ('item', 'بند المرتب ده مش موجود. ارجع لمسير الرواتب وافتح البند من هناك.'),
    'Payroll item missing.': ('item', 'بند المرتب ده مش موجود. ارجع لمسير الرواتب وافتح البند من هناك.'),
    'Missing run': ('run', 'المسير اللي البند ده تابع له مش موجود. ارجع لمسير الرواتب.'),
    'Receipt item mismatch.': ('mismatch', 'الإيصال اللي بتحاول تأكيده مش تابع لبند المرتب ده. افتح الصفحة من جديد.'),
    'Explicit monthly review required.': (
        'confirm', 'تحديث إجمالي الشهر محتاج مراجعة صريحة: راجع الأيام الحالية وعلّم على خانة التأكيد.'),
    'Monthly days changed; review again.': (
        'changed', 'الأيام اتغيّرت بعد ما راجعت الإجمالي. راجع الأيام الحالية من جديد قبل التحديث.'),
    'Explicit review required.': (
        'review_required', 'يجب مراجعة اليوم قبل الحفظ. افتح المراجعة، وتأكد من الساعات، ثم احفظ.'),
    'Paid item refuses daily award.': ('paid', 'البند ده اتصرف خلاص، فمينفعش يتسجل له أجر يومي.'),
    'Closed leave month refuses daily award.': ('closed', 'شهر الإجازات ده مقفول، فمينفعش يتسجل له أجر يومي.'),
    'Editable matching payroll period required.': ('period', 'المسير مش مفتوح للتعديل، فمينفعش يتسجل أجر يومي.'),
    'Approved consistent same-day attendance required.': (
        'attendance', 'مفيش حضور معتمد ومتسق في اليوم ده، فمينفعش يتسجل أجر إضافي عليه.'),
    'Exact unique fields required.': ('fields', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.'),
    'Exact stored hour precision required.': ('hours', 'الساعات لازم تكون رقم بحد أقصى ست خانات عشرية، من غير تقريب.'),
    'Bounded reason required.': ('reason', 'اكتب سبب التعديل، وبحد أقصى ألفين حرف.'),
    'Replacement requires explicit correction reason.': ('reason', 'التصحيح محتاج سبب مكتوب صراحةً.'),
    'Zero hours only corrects a prior award, never a new award.': (
        'zero', 'صفر ساعات بيصحّح قرار قديم بس. لو اليوم مفيهوش أجر إضافي، متسجلوش من الأساس.'),
    'At most six fractional hour digits; no rounding.': ('hours', 'الساعات لازم تكون بحد أقصى ست خانات عشرية، من غير تقريب.'),
    'Positive storage-bounded manual hours required; no amount rounded.': (
        'hours', 'الساعات المدخلة لازم تكون موجبة ومسجلة زي ما هي، من غير تقريب.'),
    'Explicit rate divisor required.': ('divisor', 'معدل القسمة (٨ أو ٩) مش محدد للبند ده. راجع إعداد البند.'),
    'Matching payroll period required.': ('period', 'اليوم ده مش جوه فترة المسير. اختار يوم من الشهر نفسه.'),
    'Excess hours require explicit reason.': ('reason', 'الساعات أكتر من المتاح في اليوم، فلازم سبب مكتوب.'),
}

# The manual opening screen. Its blanket line ("review the values, the employee and the permission") named no rule at all.
_OPENING = {
    'Explicit human confirmation and bounded reason required.': (
        'confirm', 'الحفظ محتاج تأكيد صريح وسبب مكتوب. راجع المجموعة وعلّم على التأكيد.'),
    'Reviewed source changed.': ('changed', 'مصدر المراجعة اتغيّر بعد ما راجعته. راجع المصدر الحالي من جديد.'),
    'Stored source integrity mismatch.': (
        'integrity', 'بيانات المصدر المحفوظة مش مطابقة لبصمتها. أعد مراجعة المصدر قبل الحفظ.'),
    'Opening source selection changed; review current source first.': (
        'changed', 'اختيار المصدر اتغيّر. راجع المصدر الحالي الأول وبعدين احفظ.'),
    'Confirmed current-epoch source required.': (
        'stale', 'المصدر المعتمد مش من الحالة الحالية للنظام. أعد المراجعة بعد آخر استعادة.'),
    'Source replaced; explicitly review the current selection.': (
        'changed', 'المصدر اتبدل. راجع الاختيار الحالي صراحةً قبل الحفظ.'),
    'Confirmed source integrity mismatch.': (
        'integrity', 'المصدر المعتمد مش مطابق لبصمته. أعد المراجعة.'),
    'Malformed opening receipt evidence.': (
        'receipt', 'إيصال الفتحة المحفوظ تالف. أعد إنشاء المراجعة من المصدر.'),
    'Current active employee required.': ('employee', 'الموظف لازم يكون موجود وعلى رأس العمل. راجع اختيار الموظف.'),
    'Canonical leave category changed; reviewed evidence is stale.': (
        'stale', 'تصنيف الإجازة اتغيّر بعد المراجعة. راجع المصدر من جديد.'),
    'Existing opening receipt; use a reviewed adjustment.': (
        'existing', 'فيه إيصال فتحة مسجّل بالفعل للموظف ده. استخدم تعديل مُراجَع بدل فتحة جديدة.'),
    'Existing ledger evidence for these categories; not treated as equivalent. Use a reviewed adjustment.': (
        'existing', 'فيه حركات مسجّلة على الأرصدة دي بالفعل، ومش بنعتبرها مكافئة. استخدم تعديل مُراجَع.'),
    'Existing leave records for these categories; not treated as already reflected.': (
        'existing', 'فيه سجلات إجازات مسجّلة على الأرصدة دي، ومش بنعتبرها منعكسة. استخدم تعديل مُراجَع.'),
    'Complete A/W/H confirmed source required.': (
        'source', 'المصدر المعتمد لازم يغطي التصنيفات التلاتة (سنوية، راحة أسبوعية، عطلة رسمية) كاملة.'),
    'Confirmed source must share employee, basis date and reason.': (
        'source', 'المصدر المعتمد لازم يكون لنفس الموظف ونفس تاريخ الأساس ونفس السبب.'),
    'Manual opening must be finite and nonnegative.': ('value', 'الرصيد الافتتاحي لازم يكون رقم موجب.'),
    'Exact nonnegative decimal text required.': (
        'value', 'الرصيد الافتتاحي لازم يتكتب رقم عادي من غير رموز ولا حروف.'),
    'Reviewed apply digest required.': ('confirm', 'الاعتماد محتاج بصمة المراجعة. أعد فتح المراجعة وحاول تاني.'),
    'Confirmed selection id required.': ('reference', 'الاختيار المعتمد مش محدد. افتح الصفحة من جديد.'),
    'Selection was already applied with different reviewed evidence.': (
        'existing', 'الاختيار ده اتعمله اعتماد قبل كده بمراجعة مختلفة. راجع الإيصال المحفوظ.'),
    'Reviewed opening evidence is stale; review again.': ('stale', 'المراجعة قديمة. راجع من جديد قبل الاعتماد.'),
    'Exact opening operation fields required.': (
        'fields', 'البيانات الجاية من الشاشة مش مطابقة لخاناتها. أعد تحميل الصفحة وحاول تاني.'),
    'Exact opening references required.': (
        'reference', 'المرجع اللي بتحاول تفتحه مش معروف للنظام. افتح الصفحة من جديد.'),
    'Exact stored source references required.': (
        'reference', 'مرجع المصدر المحفوظ مش مطابق. أعد فتح المجموعة من جديد.'),
    'Unknown opening operation.': ('operation', 'العملية المطلوبة مش معروفة للنظام. أعد تحميل الصفحة وحاول تاني.'),
    'Exact identity required.': ('identity', 'جلستك اتغيّرت. سجّل الدخول من جديد.'),
    'Current payroll operator session required.': ('identity', 'جلستك اتغيّرت. سجّل الدخول من جديد.'),
    'Exact confirmed selection required.': (
        'stale', 'المجموعة اللي بتراجعها اتغيّرت أو مش موجودة. افتح الشاشة من جديد.'),
}

# The department-file comparison. Its line named three checks in one sentence ("check the export reference, the department
# file and the fingerprint file"), so the owner could not tell which one refused.
_COMPARE = {
    'Exact export reference required.': ('reference', 'مرجع التصدير مش معروف للنظام. افتح الشاشة من جديد.'),
    'Bounded original files required.': (
        'files', 'لازم ترفع ملف القسم وملف البصمة، وكل ملف لازم يكون في حدود الحجم المكتوب جنب الخانة.'),
    'Fingerprint identity collision requires review.': (
        'identity', 'ملف البصمة فيه تعارض هوية محتاج مراجعة. راجع الموظفين المتعارضين قبل المقارنة.'),
    'Comparison exceeds bounded stored review size.': (
        'size', 'المقارنة أكبر من الحد المسموح للمراجعة المحفوظة. راجع شهر أقصر أو قسم الملف.'),
    'Invalid original fingerprint workbook.': (
        'original', 'الملف اللي رفعته مش نسخة أصلية من الملف اللي نزّلته. نزّل الملف من الشاشة تاني وارفعه زي ما هو.'),
    'Required fingerprint workbook parts missing.': (
        'parts', 'الملف ناقص أجزاء. ارفع الملف الكامل اللي نزّلته من الشاشة من غير ما تقصّه.'),
    'invalid_fingerprint_workbook_decode': (
        'decode', 'الملف مش مقروء كملف Excel سليم. تأكد إنه نفس الملف اللي نزّلته من غير تعديل.'),
}

# The late-year balance screen blocks a row per employee when its evidence does not reconcile. The row used to show one
# generic badge for every cause, so the owner could not tell which employee needed which fix.
_LATE_YEAR = {
    'Actual annual leave type required.': ('type', 'نوع الإجازة السنوية مش معرّف في النظام. راجع إعدادات الإجازات.'),
    'Employment evidence is missing.': ('service', 'سجل خدمة الموظف ناقص، فالأيام مش محسومة. راجع بيانات الخدمة.'),
    'Resolve unknown or conflicting register evidence first.': (
        'evidence', 'في أيام حضور غير محسومة أو متعارضة للموظف ده. احسمها الأول وبعدين ارجع للشاشة.'),
    'Register coverage does not reconcile to employed days.': (
        'register', 'سجل الحضور مش مطابق لأيام الخدمة. راجع استيراد الحضور.'),
    'Employment date coverage does not reconcile.': (
        'service', 'تواريخ الخدمة مش متسقة مع أيام التوظيف. راجع بيانات الخدمة.'),
    'Complete normalized day-code counts are required.': (
        'register', 'تصنيف أيام الحضور ناقص. أعد استيراد الحضور.'),
    'Date evidence must belong to the selected month.': (
        'evidence', 'دليل تاريخي مش تابع للشهر المختار. راجع بيانات الشهر.'),
    'Annual tier must be 15, 21, 30 or 45 days.': (
        'tier', 'فئة الإجازة السنوية المحسوبة مش من الفئات المعتمدة (١٥ أو ٢١ أو ٣٠ أو ٤٥). راجع بيانات الموظف.'),
    'Age must be explicit nonnegative integer or unknown.': (
        'age', 'تاريخ ميلاد الموظف مش مسجل، وسنوات التأمين مش كافية لحسم الفئة.'),
    'Insurance years must be explicit nonnegative Decimal or unknown.': (
        'insurance', 'سنوات التأمين مش مسجلة للموظف ده. أدخلها في شاشة سنوات التأمينات.'),
}

_BALANCE = {
    'Invalid employee or leave type.': (
        'employee', 'الموظف أو نوع الإجازة غير صحيح. اختر الموظف ونوع الإجازة من القوائم، ثم أعد المحاولة.'),
    'Complete evidence required.': (
        'fields', 'البيانات الجاية من الشاشة مش كاملة. أعد تحميل الصفحة وحاول تاني.'),
    'Canonical day required.': ('day', 'التاريخ مش مظبوط. اختر تاريخ صحيح وحاول تاني.'),
    'Employee source missing.': (
        'source', 'الموظف اللي بتحاول تفسّر رصيده مش موجود. افتح المصدر من جديد.'),
    'Exact unique evidence required.': (
        'fields', 'البيانات الجاية من الشاشة فيها خانة مكررة أو زيادة. أعد تحميل الصفحة وحاول تاني.'),
}

_RECEIPT = {
    # The two refusals of the returned-workbook store that had no sentence: the route looked up a text nobody had
    # written, so the owner read the blanket line and the real reason only reached the log (11 Dec 2026).
    'Stored returned evidence integrity mismatch.': (
        'evidence', 'الأدلة المحفوظة لهذا الملف مش سليمة، فمش هنستخدمها في المراجعة. ارفع الملف من جديد، ولو الرسالة اتكررت بلّغ مسؤول النظام.'),
    'Unverified receipt does not match original returned evidence.': (
        'unverified', 'الملف اللي رجعته مش مطابق للأدلة الأصلية المحفوظة له، فمش هيتسجل. ارفع نفس الملف اللي نزّلته من غير تعديل، أو نزّل نسخة جديدة من الشاشة.'),
    'Invalid receipt method.': ('method', 'طريقة الدفع اللي مختارة مش معروفة. اختر طريقة من القائمة.'),
    'Nothing remains to record.': ('nothing_due', 'مفيش مبلغ متبقي على القسيمة دي. راجع المدفوع قبل ما تسجّل استلام.'),
    'The register is not approved yet.': (
        'not_approved', 'كشف الرواتب لسه ما اتعتمدش من المدير المالي. سجّل الاستلام بعد الاعتماد.'),
    # The four refusals of the register approval step. The route used to swallow all of them into one word, so HR read
    # "HR has not sent it, and the approval is the finance manager's" whether the register was already approved, the
    # run was in the wrong state, or the account was simply not the finance manager (11 Dec 2026).
    'Only the finance manager marks the register approved.': (
        'approve_role', 'اعتماد الكشف من المدير المالي بس. سجّل الدخول بحساب المدير المالي واعتمد الكشف من هناك.'),
    'HR has not sent the register to finance.': (
        'approve_not_sent', 'الموارد البشرية لسه ما بعتتش الكشف للمالية. ابعت الكشف للمالية من نفس المسير، وبعدها اعتمده.'),
    'The register is already approved.': (
        'approve_done', 'الكشف ده معتمد خلاص، ومفيش اعتماد تاني عليه. افتح المسير لو محتاج تشوف الدفعات المسجلة.'),
    'The payroll run is not in an approvable state.': (
        'approve_state', 'المسير مش في حالة تسمح باعتماد الكشف. لازم المسير يكون معتمد أو مقفول قبل اعتماد الكشف.'),
    # The refusals of the department return step. They were English sentences, so the manager who uploaded the file
    # read one generic line while the cause sat in the log. Each now has a code, and the screen prints its own sentence
    # in the page's language (batch 2, 11 Dec 2026).
    'Exact export reference required.': (
        'reference', 'مرجع التصدير مش معروف للنظام. افتح شاشة ملفات الأقسام من جديد واختار التصدير من القائمة، وبعدها ارفع الملف المرتجع.'),
    'Bounded return required.': (
        'return_size', 'الملف المرتجع فاضي أو أكبر من الحجم المسموح. ارفع ملف القسم المرتجع زي ما استلمته من غير إضافات.'),
    'Stored source contract required.': (
        'export_contract', 'التصدير ده مش مسجل في النظام أو سجله اتغير. اعمل تصدير جديد للملف، وبعدها ارفع المرتجع عليه.'),
    'Workbook export unavailable.': (
        'export_missing', 'ملف التصدير الأصلي مش موجود. اعمل تصدير جديد للملف قبل ما ترفع المرتجع.'),
    'Workbook belongs to an earlier restore epoch.': (
        'export_epoch', 'الملف المصدَّر من نسخة استعادة قديمة. اعمل تصدير جديد بعد آخر استعادة، وبعدها ارفع المرتجع.'),
    'Workbook source changed; regenerate and review.': (
        'export_source_changed', 'بيانات المصدر اتغيرت بعد التصدير. اعمل تصدير جديد للملف وراجعه، وبعدها ارفع المرتجع.'),
    'Stored workbook manifest integrity mismatch.': (
        'export_manifest', 'سجل الملف المصدَّر مش مطابق. اعمل تصدير جديد للملف قبل ما ترفع المرتجع.'),
    'Workbook has unresolved global or day issues.': (
        'return_unresolved', 'الملف المرتجع فيه مشاكل عامة أو مشاكل في أيام لسه ما اتحلتش. حل المشاكل الظاهرة على الشاشة، وبعدها ارفع الملف تاني.'),
    'Invalid workbook container.': (
        'return_container', 'الملف اللي اترفع مش ملف Excel صالح. ارفع نفس الملف المرتجع اللي استلمته من القسم.'),
}

# The device-side refusals. The engine raises the code itself as its refusal text (app.leave_preview_segments), so the
# key is the code, and both preview screens print the one sentence below - a secondary device cannot show a figure it
# cannot prove, and the sentence says why and where to look instead.
_DEVICE = {
    'insurance_history_unavailable_on_device': (
        'device_history',
        'غير متاح على هذا الجهاز: سجل سنوات التأمينات على الجهاز الرئيسي. راجع الجهاز الرئيسي'),
}
# Nine codes raised in app/main.py reached the error page as the code itself in all three languages. Each sentence says
# what the owner has to do next, in the tone of the tables above.
_RAW_CODES = {
    'salary_history_inconsistent': (
        'salary_history_inconsistent', 'سجل تغييرات الراتب غير متسق: القيمة اللي في ملف الموظف مش مطابقة لآخر تغيير مسجّل، فمش ممكن نحدد راتبه في أول الشهر. راجع سجل التغييرات (تاريخ السريان والقيمة القديمة والجديدة) وصحّحه، وبعدين ابني الكشف تاني.'),
    'invalid_report_export': (
        'report', 'تعذر حفظ التقرير: الصيغة المطلوبة لازم تكون Excel أو PDF، أو إن الملف طالع فاضي. أعد توليد التقرير من الشاشة وحاول تاني.'),
    'security_department_not_configured': (
        'department', 'مفيش قسم نشط اسمه قسم الأمن، فمش ممكن نحدد موظفي الأمن. من شاشة الموظفين ← الأقسام، أنشئ قسمًا اسمه Security أو Security Dept أو الأمن، أو غيّر اسم قسم الأمن إلى أحد الأسماء دي، وتأكد إنه نشط، وبعدين أعد المحاولة.'),
    'security_department_must_have_at_least_two_active_employees': (
        'employees', 'قسم الأمن لازم يكون فيه موظفين نشطين، واثنين على الأقل. أكمل بيانات الموظفين أو راجع قسم الأمن.'),
    'security_employee_identifiers_are_ambiguous_for_excel_mapping': (
        'identity', 'فيه رقم أو كود موظف متكرر لأكثر من موظف في قسم الأمن، فمش ممكن نعرف اليوم بتاع مين. راجع أرقام الموظفين.'),
    'security_employee_identifiers_must_resolve_to_at_least_two_employees': (
        'identity', 'أرقام موظفين قسم الأمن كلها بتوصل لنفس الموظف. راجع أرقام الموظفين في ملف الموظف.'),
    'no_employee_identifiers_configured': (
        'identity', 'مفيش أرقام موظفين مسجلة، فمش ممكن نربط ملف البصمة بالموظفين. سجّل كود الموظف أو رقم البصمة في ملف الموظف الأول.'),
    'unsupported_attendance_source_type': (
        'source', 'نوع ملف الحضور مش معروف. اختار تقرير البرنامج أو ملف البصمة.'),
    'attendance_import_issue_not_found': (
        'reference', 'المشكلة اللي بتحاول تحلها مش موجودة في دفعة الاستيراد دي. افتح دفعة الاستيراد تاني.'),
    'security_roster_day_not_ready_for_approval': (
        'ready', 'اليوم ده مش جاهز للاعتماد: فيه تعارض أو بيانات ناقصة. راجع اليوم قبل ما تعتمده.'),
}

# Refusals on the payroll run screen and the debts screen. Three different overtime refusals and the deduction and
# reversal ones used to share one dead code each, so the owner read "the operation could not be done" or, worse, the
# payment sentence on a reversal he was attempting (review, 11 Dec 2026). Each engine text gets its own code and its own
# sentence in the three languages.
_PAYROLL_ROUTE = {
    'Overtime can be approved only while payroll is draft or reopened.': (
        'overtime_state', 'الموافقة على الأوفرتايم بتتم والمسير مسودة أو معاد فتحه بس. المسير ده مش في الحالة دي.'),
    'Daily overtime requires daily source review, not monthly approval.': (
        'overtime_daily', 'الأوفرتايم اليومي بيتعتمد من مراجعة الأيام يوم بيوم، مش من موافقة شهرية. افتح شاشة مراجعة الأيام.'),
    'Positive overtime hours are required before approval.': (
        'overtime_hours', 'مفيش ساعات أوفرتايم موجبة على البند ده، فمفيش حاجة تتعتمد. سجّل الساعات الأول.'),
    'A payroll item with recorded payments cannot be edited; record an adjustment separately.': (
        'deduction_paid', 'البند ده عليه دفعات مسجّلة، فمينفعش يتعدّل. سجّل التسوية من لوحة الدفعات بدل التعديل.'),
    'A reason is required to cancel a deduction.': (
        'deduction_reason', 'إلغاء الخصم محتاج سبب مكتوب. اكتب سبب الإلغاء وبعدين جرّب تاني.'),
    'Conflict review is possible only while payroll is draft or reopened.': (
        'review_state', 'مراجعة تعارض الغياب بتتم والمسير مسودة أو معاد فتحه بس. المسير ده مش في الحالة دي.'),
    'لا يوجد تعارض غياب مع إجازة مدفوعة قائم لهذا البند.': (
        'no_conflict', 'مفيش تعارض غياب مع إجازة مدفوعة على البند ده دلوقتي، فمفيش حاجة تتراجع. أعد تحميل الصفحة.'),
    'A written reason is required to reverse a debt payment.': (
        'reverse_reason', 'إلغاء دفعة سداد محتاج سبب مكتوب. اكتب السبب وبعدين جرّب تاني.'),
    'Debt payment not found.': (
        'payment_missing', 'الدفعة اللي بتحاول تلغيها مش موجودة. أعد تحميل الصفحة.'),
    'This debt payment is already reversed.': (
        'reverse_already', 'الدفعة دي ملغاة بالفعل، فمينفعش تتلغي تاني.'),
    'Debt not found.': (
        'debt_absent', 'المديونية المطلوبة مش موجودة. أعد تحميل الصفحة واختار المديونية من القائمة.'),
}

# The debts screen refusals. The route sent one code for all of them and the screen printed the sentence for
# recording a payment, so a debt that was already paid read as a wrong amount (reviewer, 11 Dec 2026).
_DEBTS = {
    'This debt is already paid.': (
        'debt_paid', 'المديونية دي مسددة بالفعل، فمينفعش يتسجل عليها سداد جديد.'),
    'Payment method must be one of: cash, bank transfer, wallet, WeChat.': (
        'debt_method', 'طريقة السداد مش من الطرق المتاحة. اختار نقدي أو تحويل بنكي أو محفظة أو WeChat.'),
    'The payment amount must be positive.': (
        'debt_amount', 'المبلغ لازم يكون أكبر من صفر. اكتب المبلغ اللي اتسدد فعلاً.'),
    'The payment is more than the remaining debt.': (
        'debt_over', 'المبلغ أكبر من المتبقي على المديونية. راجع المتبقي واكتب مبلغًا لا يتجاوز المتبقي.'),
}

OWNER_MESSAGES = {**_POLICY, **_OVERTIME, **_OPENING, **_COMPARE, **_LATE_YEAR, **_BALANCE, **_RECEIPT, **_DEVICE, **_PAYROLL_ROUTE, **_DEBTS,
                  **_RAW_CODES}
# Per screen, because a code can mean different things on different screens: 'changed' on the policy page is the base
# policy, on the overtime page it is the day totals. A screen looks up its own table.
POLICY_SENTENCES = {code: sentence for code, sentence in _POLICY.values()}
DEVICE_SENTENCES = {code: sentence for code, sentence in _DEVICE.values()}
OVERTIME_SENTENCES = {code: sentence for code, sentence in _OVERTIME.values()}
OPENING_SENTENCES = {code: sentence for code, sentence in _OPENING.values()}
COMPARE_SENTENCES = {code: sentence for code, sentence in _COMPARE.values()}
LATE_YEAR_SENTENCES = {code: sentence for code, sentence in _LATE_YEAR.values()}
# The balance screen's route can refuse with its own messages, and with the shared opening/policy ones it calls into.
BALANCE_SENTENCES = {code: sentence for code, sentence in {**_POLICY, **_OPENING, **_BALANCE}.values()}
RECEIPT_SENTENCES = {code: sentence for code, sentence in _RECEIPT.values()}
# The comparison route also catches a file that is not a readable workbook; it has no engine text, so the route names it.
COMPARE_SENTENCES.setdefault('file', 'الملف مش مقروء كملف Excel سليم. تأكد إنه نفس الملف اللي نزّلته من غير تعديل.')
SENTENCES = {code: sentence for code, sentence in OWNER_MESSAGES.values()}

# Refusals that can never reach the owner's screen, each with the reason it cannot. The gate in
# `scripts/i18n_backend_audit.py` fails on any refusal that is neither in `OWNER_MESSAGES` nor listed here, so a
# new internal refusal has to be looked at once instead of reaching a screen as a bare code.
GENERIC_ON_PURPOSE = {
    # ---- app/leave_carry_expiry_routes.py ----
    'Bounded input required.': 'refused in app/leave_carry_expiry_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/department_workflow_routes.py ----
    'Bounded return required.': 'refused in app/department_workflow_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_carry_expiry_routes.py ----
    'Choose an actual own grant.': 'refused in app/leave_carry_expiry_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_manual_opening_routes.py ----
    'Displayed policy version required.': 'refused in app/leave_manual_opening_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_carry_expiry_routes.py ----
    'Employee required.': 'refused in app/leave_carry_expiry_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    'Exact fields required.': 'refused in app/leave_carry_expiry_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/department_workflow_routes.py ----
    'Exact insurance evidence required.': 'refused in app/department_workflow_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_balance_explanation_routes.py ----
    'Exact selected source required.': 'refused in app/leave_balance_explanation_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/department_workflow_routes.py ----
    'Exact source selection required.': 'refused in app/department_workflow_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_manual_opening_routes.py ----
    'Exact stored reference required.': 'refused in app/leave_manual_opening_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/department_workflow_routes.py ----
    'Explicit bounded receipt page required.': 'refused in app/department_workflow_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_carry_expiry_routes.py ----
    'Explicit confirmation required.': 'refused in app/leave_carry_expiry_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_late_year_routes.py ----
    'Explicit four-digit year required.': 'refused in app/leave_late_year_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_carry_expiry_routes.py ----
    'Grant review scope exceeded.': 'refused in app/leave_carry_expiry_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/department_workflow_routes.py ----
    'Receipt page outside saved evidence.': 'refused in app/department_workflow_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_late_year_routes.py ----
    'Representable earning year required.': 'refused in app/leave_late_year_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_carry_expiry_routes.py ----
    'Reviewed identity changed.': 'refused in app/leave_carry_expiry_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/leave_manual_opening_routes.py ----
    'This review screen supports the displayed policy version only.': 'refused in app/leave_manual_opening_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- app/department_workflow_routes.py ----
    'Unverified or changed saved receipt evidence.': 'refused in app/department_workflow_routes.py, which answers a refusal with owner_message(exc); the screen prints its own sentence',
    # ---- the device client's own output, which no page renders ----
    'pairing_failed': 'printed by the device pairing command in app/sync_device_cli.py; no page renders it',
    'device_id_in_use': 'printed by the device pairing command in app/sync_device_cli.py; no page renders it',
    'epoch_mismatch': 'printed by the device sync command in app/sync_device_cli.py; no page renders it',
    'source_missing': 'printed by the device sync command in app/sync_device_cli.py; no page renders it',
    'network_error': 'printed by the device sync command in app/sync_device_cli.py; no page renders it',
    'local_error': 'printed by the device sync command in app/sync_device_cli.py; no page renders it',
}


def owner_message(exc: BaseException) -> tuple[str, str]:
    """(code, Arabic sentence) for a refusal; ('1', '') when the engine's text has no sentence yet.

    '1' is the code the screens already used for "the operation was refused": an unmapped refusal keeps that URL, and
    the screen prints its own sentence for it (app.refusal_messages.sentence_for_code returns '' for a code the screen's
    table does not know), so nothing that read the old link changes meaning.
    """
    text = str(exc).strip()
    hit = OWNER_MESSAGES.get(text)
    if hit is None:
        # The engine's own code wins over its words. AdvanceError and its siblings already carry the code the screen
        # branches on (`request_window`, `reject_state`, ...), and reading only the English text threw it away: the
        # route then sent the unknown code '1' and the screen could not print the rule sentence it has a branch for.
        code = getattr(exc, 'code', None)
        if isinstance(code, str) and code.strip():
            return code.strip(), ''
        log.warning('refusal without an owner sentence: %s', text)
        return '1', ''
    return hit


# The one line for a refusal that has no sentence of its own: the owner still has to know what to do. Every screen keeps
# its own specific sentence for the refusals it knows; this is only what is left when nothing specific can be said
#Formal Arabic, because the interface does not use the spoken form (Mo's rule).
GENERIC_CODE = '1'
# Technical failure message: the reader is told to call the technician who installed the system, not the HR manager role.
GENERIC_SENTENCE = 'حدث خطأ غير متوقع. أعد المحاولة، وإذا تكرر كلّم مسؤول التشغيل.'


def sentence_for_code(code: str | None, table: dict | None = None) -> str:
    """The sentence a screen prints for a code in its URL, or '' when its own table has none.

    the generic line used to be returned for the unmapped code '1', so the screen's own sentence -
    the one that tells the manager what to check - never appeared in the refusal path at all, and every refusal read
    "unexpected error". The decision is the other way round: an unknown code leaves the sentence to the screen, and the
    generic line is for a screen that has no sentence of its own.
    """
    code = code or GENERIC_CODE
    return (SENTENCES if table is None else table).get(code, '')

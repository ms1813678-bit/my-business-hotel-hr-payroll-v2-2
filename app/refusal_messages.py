"""Owner-facing sentences for the refusals a screen can hit, keyed by the engine's own refusal text.

A route that catches the refusal and redirects with one blanket sentence leaves the owner without the reason: he pressed
save, the screen said "could not save", and nothing said which field or which rule refused it (Main, 9 Dec 2026: «رسالة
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

OWNER_MESSAGES = {**_POLICY, **_OVERTIME}
# Per screen, because a code can mean different things on different screens: 'changed' on the policy page is the base
# policy, on the overtime page it is the day totals. A screen looks up its own table.
POLICY_SENTENCES = {code: sentence for code, sentence in _POLICY.values()}
OVERTIME_SENTENCES = {code: sentence for code, sentence in _OVERTIME.values()}
SENTENCES = {code: sentence for code, sentence in OWNER_MESSAGES.values()}


def owner_message(exc: BaseException) -> tuple[str, str]:
    """(code, Arabic sentence) for a refusal; ('1', '') when the engine's text has no sentence yet.

    '1' is the code the screens already used for "the operation was refused": an unmapped refusal keeps that URL and the
    screen's own blanket sentence, so nothing that read the old link changes meaning.
    """
    text = str(exc).strip()
    hit = OWNER_MESSAGES.get(text)
    if hit is None:
        log.warning('refusal without an owner sentence: %s', text)
        return '1', ''
    return hit


def sentence_for_code(code: str | None, table: dict | None = None) -> str:
    """The sentence a screen prints for a code in its URL; empty when the code has none (the screen keeps its own line)."""
    return (SENTENCES if table is None else table).get(code or '', '')

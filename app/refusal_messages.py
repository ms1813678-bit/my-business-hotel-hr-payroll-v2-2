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

OWNER_MESSAGES = dict(_POLICY)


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

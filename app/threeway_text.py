"""Wording for the three-source comparator issues (U9). Arabic is the key and the primary text.

Every sentence here is NEW WORDING awaiting Mo's approval before merge; the report lists them. Departments and job titles are never
translated. `describe(issue, language)` returns the sentence plus the difference line; unknown codes get one generic sentence and
nothing from the input is echoed back except short language-neutral values such as 08:02, OFF or A.
"""
from __future__ import annotations

import re

from app.threeway_types import ISSUE_CODES

_SENTENCES: dict[str, tuple[str, str, str]] = {
    "schedule_off_or_leave_but_punched": (
        "الجدول يحدد راحة أو إجازة لهذا اليوم لكن توجد بصمة: ده شغل في يوم راحة. اختر القرار — بدل، أو راحة بديلة، أو تجاهل. القرار بيتسجل ويقفل البند، والفلوس مش محسوبة: بدل يوم الراحة رقم يحدده محمد.",
        "The schedule shows a day off or leave for this day, but there are fingerprint punches: this is work on a rest day. Choose the decision - compensation, substitute rest, or ignore. The decision is recorded and closes the item; no money is computed: the substitute for a rest day is Mo's number.",
        "排班表显示当天休息或请假，但有指纹打卡记录：这属于休息日上班。请选择处理方式——补休、替代休息或忽略。决定会被记录并关闭该项，金额不计算：休息日补偿由 Mohamed 决定。"),
    "official_holiday_but_punched": (
        "اليوم عطلة رسمية مسجلة وفيه بصمة: ده شغل في عطلة رسمية. اختر القرار — بدل، أو راحة بديلة، أو تجاهل. القرار بيتسجل ويقفل البند، والفلوس مش محسوبة: بدل العطلة الرسمية رقم يحدده محمد.",
        "This day is a recorded official holiday and it carries fingerprint punches: this is work on an official holiday. Choose the decision - compensation, substitute rest, or ignore. The decision is recorded and closes the item; no money is computed: the compensation for an official holiday is Mo's number.",
        "当天是已登记的法定节假日且有指纹打卡记录：这属于法定节假日上班。请选择处理方式——补休、替代休息或忽略。决定会被记录并关闭该项，金额不计算：法定节假日补偿由 Mohamed 决定。"),
    "department_leave_but_punched": (
        "ملف القسم يسجل إجازة أو غيابًا لهذا اليوم لكن توجد بصمة.",
        "The department workbook records leave or absence for this day, but there are fingerprint punches.",
        "部门工作簿记录当天请假或缺勤，但有指纹打卡记录。"),
    "department_present_no_punches": (
        "ملف القسم يسجل حضورًا لهذا اليوم لكن لا توجد بصمة. راجع اليوم قبل احتسابه في الراتب.",
        "The department workbook records presence for this day, but there are no fingerprint punches. Review the day before it counts toward salary.",
        "部门工作簿记录当天出勤，但没有指纹打卡记录。请先核对，再计入工资。"),
    "schedule_shift_no_punches": (
        "الجدول يحدد وردية لهذا اليوم لكن لا توجد بصمة. راجع اليوم قبل احتسابه في الراتب.",
        "The schedule has a shift for this day, but there are no fingerprint punches. Review the day before it counts toward salary.",
        "排班表安排了当天班次，但没有指纹打卡记录。请先核对，再计入工资。"),
    "shift_start_outside_window": (
        "أول بصمة خارج نافذة المطابقة لبداية الوردية في الجدول.",
        "The first punch is outside the matching window for the shift start in the schedule.",
        "第一次打卡不在排班表班次开始时间的匹配范围内。"),
    "schedule_department_presence_differs": (
        "الجدول وملف القسم مختلفان: أحدهما يسجل عملًا والآخر يسجل إجازة.",
        "The schedule and the department workbook differ: one records work and the other records leave.",
        "排班表与部门工作簿不一致：一个记录上班，另一个记录请假。"),
    "schedule_department_leave_differs": (
        "الجدول وملف القسم يسجلان إجازتين مختلفتين في هذا اليوم.",
        "The schedule and the department workbook record different leave types for this day.",
        "排班表与部门工作簿记录的请假类型不一致。"),
    "fingerprint_incomplete_endpoints": (
        "بصمات هذا اليوم لا تعطي وقت حضور ووقت انصراف معًا.",
        "The fingerprint punches for this day do not give both a check-in and a check-out time.",
        "当天的指纹打卡记录无法同时确定上班和下班时间。"),
    "attendance_rest_day_has_punches": (
        "المصادر متطابقة على يوم راحة، لكن الصف فيه بصمة: مش بيتعمد كراحة تلقائيًا. راجع اليوم واختر القرار.",
        "The sources agree on a rest day, but the row carries a punch: it is not approved as a rest day automatically. Review the day and choose the decision.",
        "数据来源一致认为是休息日，但该行有打卡记录：不会自动按休息日审批。请核对当天并选择处理方式。"),
    "attendance_rest_day_not_a_rest_day": (
        "المصادر متطابقة على يوم بدون بصمة، لكن اليوم مش مسجل راحة في الجدول ولا في ملف القسم: مش بيتعمد تلقائيًا. راجع اليوم.",
        "The sources agree on a day without punches, but neither the schedule nor the department workbook records it as a rest day: it is not approved automatically. Review the day.",
        "数据来源一致认为是无打卡的一天，但排班表和部门工作簿都没有记录为休息日：不会自动审批。请核对该天。"),
    "auto_approval_no_attendance_day": (
        "المصادر متطابقة على يوم عمل، لكن مفيش صف حضور لهذا اليوم: مش بيتعمد تلقائيًا. راجع اليوم.",
        "The sources agree on a work day, but no attendance row exists for this day: it is not approved automatically. Review the day.",
        "数据来源一致认为是工作日，但该天没有考勤记录：不会自动审批。请核对该天。"),
    "attendance_rest_day_is_a_leave_day": (
        "فيه مصدر مسجل بيقول إن اليوم ده إجازة، مش راحة: الإجازة بتتخصم من الرصيد ومكانها مسار الإجازات، مش اعتماد راحة. راجع اليوم من شاشة الإجازات.",
        "A recorded source says this day is a leave, not a rest day: a leave is charged against the balance and belongs to the leave path, not a rest-day approval. Review the day on the leave screen.",
        "已登记的数据来源显示当天是请假而非休息日：请假会扣减余额，应走请假流程，而不是休息日审批。请在请假页面核对该天。"),
    "attendance_rest_day_is_absence": (
        "مصدر مسجل بيقول إن اليوم ده شغل (كود P أو وردية) ومفيش بصمة خالص: ده غياب، مش راحة. اليوم مش بيتعتمد راحة وبيتبعت لمراجعة الموارد البشرية تحدد غياب أو إجازة.",
        "A recorded source says this day is work (code P or a shift) and there is no punch at all: this is an absence, not a rest day. The day is not approved as rest; it goes to HR to record an absence or a leave.",
        "已登记的数据来源显示当天为工作日（P 代码或排班），且完全没有打卡记录：这属于缺勤，不是休息日。该天不会按休息日审批，将交给人事登记缺勤或请假。"),
    "attendance_rest_day_leave_receipt_recorded": (
        "اليوم عطلة رسمية وفيه إيصال إجازة مسجل لنفس الموظف في نفس اليوم: مش هنخمّن مين صاحب اليوم. اليوم محتاج قرار من الموارد البشرية قبل أي اعتماد، والإجازة سايبينها في الرصيد لحد ما القرار يتسجل.",
        "This day is an official holiday and the same employee has a recorded leave receipt for it: the day is not guessed either way. HR decides before anything is approved, and the leave stays in the balance until that decision is recorded.",
        "当天是法定节假日，且同一员工当天有已登记的请假记录：不会猜测归属。需要人事先决定再审批，在决定登记前请假仍保留在余额中。"),
    "attendance_rest_day_month_locked:leave_month_closed": (
        "شهر الإجازات مقفول، فمينفعش يتكتب فيه اعتماد راحة. افتح الشهر أو راجع اليوم من شاشة الإجازات المقفولة.",
        "The leave month is closed, so no rest-day approval can be written into it. Reopen the month or review the day from the closed-leave screen.",
        "请假月份已关闭，无法写入休息日审批。请重新打开该月，或从已关闭请假页面核对该天。"),
    "attendance_rest_day_month_locked:payroll_approved": (
        "مسير الرواتب لهذا الشهر معتمد أو مقفول، فاعتماد يوم راحة بعده هيغيّر أرقام اتصرفت. افتح المسير أو راجع اليوم قبل أي اعتماد.",
        "The payroll run for this month is approved or closed, so approving a rest day now would change figures that were already settled. Reopen the run or review the day before approving.",
        "本月工资单已批准或已关闭，现在审批休息日会改变已结算的数字。请重新打开工资单，或先核对该天再审批。"),
    "attendance_rest_day_month_locked:attendance_month_approved": (
        "شهر الحضور معتمد، فمينفعش يتكتب فيه اعتماد راحة. راجع الشهر أو افتحه قبل اعتماد اليوم.",
        "The attendance month is approved, so no rest-day approval can be written into it. Review or reopen the month before approving this day.",
        "考勤月份已批准，无法写入休息日审批。请先核对或重新打开该月，再审批该天。"),
    "attendance_approving_admin_required": (
        "الاعتماد محتاج مستخدم موارد بشرية مسجل. سجّل الدخول تاني وأعد المحاولة.",
        "The approval needs a signed-in HR user. Sign in again and retry.",
        "审批需要已登录的人力资源用户。请重新登录后重试。"),
    "attendance_approval_reason_required": (
        "سبب الاعتماد ناقص أو أقصر من ٣ حروف. اكتب سببًا واضحًا وأعد المحاولة.",
        "The approval reason is missing or shorter than three characters. Write a clear reason and retry.",
        "审批原因缺失或少于三个字符。请填写明确原因后重试。"),
    "attendance_daily_record_not_found": (
        "صف اليوم مش موجود — ممكن يكون اتشال. أعد قراءة الشهر قبل أي إجراء.",
        "The day's row does not exist - it may have been removed. Read the month again before acting.",
        "该天的记录不存在——可能已被删除。请重新读取月份后再操作。"),
    "attendance_daily_record_already_approved": (
        "اليوم ده معتمد بالفعل، فمفيش حاجة تتعمل. لو محتاج تغيّره، استخدم مسار التصحيح المراجع.",
        "This day is already approved, so there is nothing to do. If it needs changing, use the reviewed correction path.",
        "该天已审批，无需操作。如需更改，请使用经审核的更正流程。"),
    "attendance_daily_record_not_reviewable": (
        "حالة اليوم مش بتسمح بالاعتماد (مرفوض أو مغلق). افتح اليوم من شاشة المراجعة وشوف حالته.",
        "The day's status does not allow approval (rejected or closed). Open the day on the review screen and read its status.",
        "该天状态不允许审批（已拒绝或已关闭）。请在审核页面打开该天查看其状态。"),
    "source_missing": (
        "مصدر مطلوب لهذا اليوم ليس فيه أي سجل لهذا الموظف.",
        "A source required for this day has no entry for this employee.",
        "当天必需的数据来源中没有该员工的记录。"),
}
# The same issue code covers a rest day (the schedule says OFF or W) and a leave day (A, S, H, a leave name). The three
# rest-day decisions belong to the rest day only, so a leave day keeps the plain "review it before it counts" wording
# instead of telling HR to choose a compensation nobody has decided (11 Dec 2026).
_LEAVE_DAY_OFF_OR_LEAVE_BUT_PUNCHED = (
    "الجدول يحدد إجازة لهذا اليوم لكن توجد بصمة. راجع اليوم قبل احتسابه في الراتب.",
    "The schedule shows a leave for this day, but there are fingerprint punches. Review the day before it counts toward salary.",
    "排班表显示当天请假，但有指纹打卡记录。请先核对，再计入工资。")
_REST_DAY_VALUES = {"OFF", "W"}
_GENERIC = ("يوجد فرق بين المصادر يحتاج إلى مراجعة.",
            "There is a difference between the sources that needs review.",
            "数据来源之间存在差异，需要核对。")
_SOURCES = {
    "fingerprint": ("البصمة", "Fingerprint", "指纹打卡"),
    "schedule": ("الجدول", "Schedule", "排班表"),
    "department": ("ملف القسم", "Department workbook", "部门工作簿"),
}
_NONE = ("لا يوجد", "None", "无")
_SEPARATOR = " | "
_LANGS = {"ar": 0, "en": 1, "zh": 2}
_VALUE = re.compile(r"^[0-9A-Za-z:+\-]{1,12}$")

assert set(_SENTENCES) == set(ISSUE_CODES)


def _build() -> dict[str, dict[str, str]]:
    en, zh = {}, {}
    rows = (list(_SENTENCES.values()) + [_LEAVE_DAY_OFF_OR_LEAVE_BUT_PUNCHED, _GENERIC]
            + list(_SOURCES.values()) + [_NONE])
    for ar, e, z in rows:
        en[ar], zh[ar] = e, z
    return {"en": en, "zh": zh}


TEXT = _build()


def sentence_triplet(code: str) -> tuple[str, str, str] | None:
    """The three languages for one code, or None. The attendance screens read these codes through attendance_reason,
    so the sentence stays here once instead of being copied into the reason table."""
    return _SENTENCES.get(code)


def source_label(source: str) -> str:
    """The Arabic label for a source key, which is also its catalog key, so the page translates it like any other word."""
    entry = _SOURCES.get(source if isinstance(source, str) else "")
    return entry[0] if entry else ""


def _index(language) -> int:
    return _LANGS.get(language if isinstance(language, str) else "", 0)


def _is_leave_day(issue) -> bool:
    """Whether the issue's own difference says the day is a leave, not a rest day."""
    diff = getattr(issue, "difference", None)
    if not isinstance(diff, dict):
        return False
    return str(diff.get("schedule") or diff.get("department") or "").strip().upper() not in _REST_DAY_VALUES


def _sentence(code, i: int, issue=None) -> str:
    if code == "schedule_off_or_leave_but_punched" and issue is not None and _is_leave_day(issue):
        return _LEAVE_DAY_OFF_OR_LEAVE_BUT_PUNCHED[i]
    return (_SENTENCES.get(code) or _GENERIC)[i] if isinstance(code, str) else _GENERIC[i]


def _value(raw, i: int) -> str:
    text = raw.strip() if isinstance(raw, str) else ""
    return text if _VALUE.match(text) else _NONE[i]


def difference_line(issue, language: str = "ar") -> str:
    """e.g. "البصمة: 08:02 | الجدول: إجازة". Only known sources, in the issue's order; values are language-neutral tokens."""
    i = _index(language)
    diff = getattr(issue, "difference", None)
    sources = getattr(issue, "sources", ())
    if not isinstance(diff, dict) or not isinstance(sources, (tuple, list)):
        return ""
    parts = [f"{_SOURCES[s][i]}: {_value(diff.get(s), i)}" for s in sources if isinstance(s, str) and s in _SOURCES]
    return _SEPARATOR.join(parts)


def describe(issue, language: str = "ar") -> str:
    """Sentence, then a new line with the difference line when there is one. Unknown code or language falls back safely."""
    i = _index(language)
    text = _sentence(getattr(issue, "code", None), i, issue)
    line = difference_line(issue, language)
    return f"{text}\n{line}" if line else text

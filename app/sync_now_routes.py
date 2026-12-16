# ruff: noqa: B008
"""Step 2 page (mockup B-m1b): the sync-now button and the automatic-sync status, on a SECONDARY device only.

GET /sync/now shows the page, POST /sync/now (session + CSRF) runs one sync. Roles: system admin and assistant manager
(writer default from 'admin/assistant as designed'; finance is refused). These are ordinary session routes, never device routes,
and the sync-only LAN gate does not list them. No value from a change row is ever shown, only a count."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_attendance_write
from app.models import AdminAccount, AuditLog
from app.sync_auto import CAIRO, SyncRunner, serves_auto_sync

# require_attendance_write is the existing bundle system_admin + assistant_manager (finance refused). It is reused only for its role set,
# so the pinned dependencies.py and the static role matrix stay unchanged.


def _clock(value):
    if value is None:
        return None
    return value.astimezone(CAIRO).strftime("%Y-%m-%d %H:%M")



# What the person at this device reads when main refused or stopped the last session. One sentence per reason the device
# can be given, in the page's own language, in words an employee can act on: the generic "tell the HR manager" told nobody
# what was wrong (16 Dec 2026). The server's own `detail`, when it sends one, wins for Arabic; the row it named is shown beside
# the sentence. Nothing here prints a stored code: a code with no sentence falls back to a sentence without one.
REFUSAL_SENTENCES = {
    "employee_edit_not_allowed": (
        "رُفض آخر إرسال: الحقل الذي عُدّل يُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية ليعدّله من عنده.",
        "The last send was refused: the field that changed is edited on the main device only. Tell the HR manager to "
        "make the change there.",
        "上次发送被拒绝：所修改的字段只能在主设备上修改。请通知人力资源经理在主设备上修改。"),
    "leave_authorship_not_allowed": (
        "رُفض آخر إرسال: بيانات ملكية طلب الإجازة (مَن سجّله) لا تُعدَّل من الجهاز. أبلغ مدير الموارد البشرية.",
        "The last send was refused: who recorded the leave request is not changed from a device. Tell the HR manager.",
        "上次发送被拒绝：请假申请的登记人信息不能在设备上修改。请通知人力资源经理。"),
    "field_not_synced": (
        "رُفض آخر إرسال: أحد الحقول المرسلة لا تتم مزامنتها. أبلغ مدير الموارد البشرية.",
        "The last send was refused: one of the fields sent does not sync. Tell the HR manager.",
        "上次发送被拒绝：所发送的字段之一不参与同步。请通知人力资源经理。"),
    "delete_not_allowed": (
        "رُفض آخر إرسال: هذا النوع من السجلات لا يُحذف من الجهاز. أبلغ مدير الموارد البشرية.",
        "The last send was refused: this kind of record is not deleted from a device. Tell the HR manager.",
        "上次发送被拒绝：此类记录不能在设备上删除。请通知人力资源经理。"),
    "insurance_fields_main_only": (
        "رُفض آخر إرسال: حقول التأمينات تُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية.",
        "The last send was refused: insurance fields are edited on the main device only. Tell the HR manager.",
        "上次发送被拒绝：保险字段只能在主设备上修改。请通知人力资源经理。"),
    "salary_notice_not_editable": (
        "رُفض آخر إرسال: إشعار الراتب يُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية.",
        "The last send was refused: a salary notice is edited on the main device only. Tell the HR manager.",
        "上次发送被拒绝：薪资通知只能在主设备上修改。请通知人力资源经理。"),
    "salary_needs_effective_date_and_reason": (
        "رُفض آخر إرسال: تعديل الراتب يحتاج تاريخ سريان وسببًا، ويُسجَّل من الجهاز الرئيسي. أبلغ مدير الموارد البشرية.",
        "The last send was refused: a salary change needs an effective date and a reason, and is recorded on the main "
        "device. Tell the HR manager.",
        "上次发送被拒绝：薪资变更需要生效日期和原因，且在主设备上登记。请通知人力资源经理。"),
    "national_id_not_valid": (
        "رُفض آخر إرسال: الرقم القومي غير صحيح (١٤ رقمًا، مع تاريخ ميلاد ومحافظة صحيحة). صحّحه من الجهاز وأعد الإرسال.",
        "The last send was refused: the national ID is not valid (14 digits, with a real birth date and a known "
        "governorate). Correct it on the device and send again.",
        "上次发送被拒绝：国民身份证号无效（14 位，且出生日期与省份代码有效）。请在设备上更正后重新发送。"),
    "value_not_decodable": (
        "رُفض آخر إرسال: قيمة أحد الحقول غير مفهومة. أعد إدخال الحقل من الجهاز، وإن تكرر أبلغ مدير الموارد البشرية.",
        "The last send was refused: one field's value could not be read. Enter that field again on the device, and if it "
        "repeats tell the HR manager.",
        "上次发送被拒绝：某个字段的值无法识别。请在设备上重新输入该字段，若再次出现请通知人力资源经理。"),
    "employee_status_not_editable_from_device": (
        "رُفض آخر إرسال: حالة الموظف تُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية.",
        "The last send was refused: an employee's status is edited on the main device only. Tell the HR manager.",
        "上次发送被拒绝：员工状态只能在主设备上修改。请通知人力资源经理。"),
    "employee_create_not_supported_yet": (
        "رُفض آخر إرسال: إضافة موظف جديد من هذا الجهاز غير مدعومة. أضِفه من الجهاز الرئيسي.",
        "The last send was refused: adding a new employee from this device is not supported. Add them on the main device.",
        "上次发送被拒绝：此设备不支持新增员工。请在主设备上添加。"),
    "leave_status_not_draft": (
        "رُفض آخر إرسال: الجهاز يرسل طلبات إجازة في حالة مسودة فقط. الطلب المعتمد أو الملغى يُعدَّل من الجهاز الرئيسي.",
        "The last send was refused: a device sends leave requests as drafts only. An approved or cancelled request is "
        "edited on the main device.",
        "上次发送被拒绝：设备只能发送草稿状态的请假申请。已批准或已取消的申请只能在主设备上修改。"),
    "not_editable": (
        "رُفض آخر إرسال: هذا التغيير يُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية.",
        "The last send was refused: this change is made on the main device only. Tell the HR manager.",
        "上次发送被拒绝：此修改只能在主设备上进行。请通知人力资源经理。"),
    "hidden_field": (
        "رُفض آخر إرسال: فيه حقل لا يقرأه هذا الجهاز فلا يعدّله. أبلغ مدير الموارد البشرية.",
        "The last send was refused: it carries a field this device may not read, so it may not change it. Tell the HR "
        "manager.",
        "上次发送被拒绝：其中包含此设备无权读取的字段，因此不能修改。请通知人力资源经理。"),
    "session_not_acceptable": (
        "رُفض آخر إرسال: حزمة تعديلات هذا الجهاز غير مقبولة. أعد المزامنة، وإن تكرر أبلغ مدير الموارد البشرية.",
        "The last send was refused: this device's batch of changes is not acceptable. Sync again, and if it repeats tell "
        "the HR manager.",
        "上次发送被拒绝：此设备的修改批次不被接受。请重新同步，若再次出现请通知人力资源经理。"),
    "incomplete_record": (
        "رُفض آخر إرسال: السجل المرتبط بهذه التعديلات ناقص في الجهاز الرئيسي. أبلغ مدير الموارد البشرية ليكمله.",
        "The last send was refused: the record these changes belong to is incomplete on the main device. Tell the HR "
        "manager to complete it.",
        "上次发送被拒绝：这些修改所属的记录在主设备上不完整。请通知人力资源经理补全。"),
    "repair_required": (
        "رُفض آخر إرسال: الجهاز الرئيسي في وضع إصلاح ولا يقبل تعديلات الأجهزة حتى ينتهي. أعد المزامنة بعد أن ينتهي "
        "مدير الموارد البشرية من الإصلاح.",
        "The last send was refused: the main device is in repair and takes no device changes until it finishes. Sync "
        "again once the HR manager has finished.",
        "上次发送被拒绝：主设备正在修复，修复完成前不接受设备修改。请在人力资源经理完成修复后重新同步。"),
    "epoch_mismatch": (
        "رُفض آخر إرسال: نسخة بيانات الجهاز الرئيسي تغيّرت (استرجاع نسخة احتياطية). لا تُعدّل شيئًا حتى يقرّر مدير "
        "الموارد البشرية أي نسخة هي الصحيحة.",
        "The last send was refused: the main device's data version changed (a backup was restored). Change nothing until "
        "the HR manager decides which copy is correct.",
        "上次发送被拒绝：主设备的数据版本已变更（恢复了备份）。在人力资源经理确定正确版本前请勿修改任何内容。"),
    "database_rejected_a_value": (
        "رُفض آخر إرسال: قيمة أحد الحقول رفضتها قاعدة البيانات. صحّح الحقل من الجهاز وأعد الإرسال.",
        "The last send was refused: the database rejected one field's value. Correct that field on the device and send "
        "again.",
        "上次发送被拒绝：数据库拒绝了某个字段的值。请在设备上更正后重新发送。"),
    "returned_pending": (
        "آخر تعديل مرسل ما زال عند مدير الموارد البشرية للمراجعة، ولن تُقبل تعديلات جديدة من هذا الجهاز حتى يبتّ فيه.",
        "The last change sent is still with the HR manager for review, and no new changes from this device are accepted "
        "until it is settled.",
        "上次发送的修改仍在人力资源经理处审核，在其处理完成前不接受此设备的新修改。"),
    "device_epoch_newer": (
        "رُفض آخر إرسال: بيانات الجهاز أحدث من نسخة الجهاز الرئيسي (استرجاع). لا تُعدّل شيئًا وأبلغ مدير الموارد البشرية.",
        "The last send was refused: this device's data is newer than the main device's copy (a restore). Change nothing "
        "and tell the HR manager.",
        "上次发送被拒绝：此设备的数据比主设备的副本更新（恢复）。请勿修改并通知人力资源经理。"),
    "device_epoch_older_decision_needed": (
        "رُفض آخر إرسال: بيانات الجهاز أقدم من نسخة الجهاز الرئيسي (استرجاع). لا تُعدّل شيئًا حتى يقرّر مدير الموارد "
        "البشرية أي نسخة هي الصحيحة.",
        "The last send was refused: this device's data is older than the main device's copy (a restore). Change nothing "
        "until the HR manager decides which copy is correct.",
        "上次发送被拒绝：此设备的数据比主设备的副本更旧（恢复）。在人力资源经理确定正确版本前请勿修改。"),
    "device_counter_ahead": (
        "رُفض آخر إرسال: ترتيب تعديلات هذا الجهاز متقدّم على الجهاز الرئيسي (استرجاع). لا تُعدّل شيئًا وأبلغ مدير الموارد "
        "البشرية.",
        "The last send was refused: this device's change order is ahead of the main device (a restore). Change nothing and "
        "tell the HR manager.",
        "上次发送被拒绝：此设备的修改顺序超出主设备（恢复）。请勿修改并通知人力资源经理。"),
    "unauthorized": (
        "رُفض الاتصال: هذا الجهاز غير مصرّح له. أبلغ مدير الموارد البشرية ليعيد ربطه.",
        "The connection was refused: this device is not authorised. Tell the HR manager to pair it again.",
        "连接被拒绝：此设备未获授权。请通知人力资源经理重新配对。"),
}
REFUSAL_GENERIC = (
    "رُفض آخر إرسال ولم تُطبَّق التعديلات. أبلغ مدير الموارد البشرية.",
    "The last send was refused and the changes were not applied. Tell the HR manager.",
    "上次发送被拒绝，修改未生效。请通知人力资源经理。")
MAX_DETAIL = 300        # the server's own sentence is shown as it is, cut to a length a notice can hold
# The refusals the device itself can clear: the value it sent is wrong, so the person fixes it and sends again. Any other
# reason needs someone on the main device, and telling the employee to "correct it here" would contradict the sentence it
# is appended to - insurance fields, for example, are edited on the main device only (16 Dec 2026).
DEVICE_CAN_FIX = {"national_id_not_valid", "value_not_decodable", "database_rejected_a_value"}


def refusal_sentence(reason, language, detail=None):
    """The sentence for a refusal reason in the page's language.

    The server's own `detail` wins in Arabic: it is the exact rule the server applied (the national-id sentence, for
    example), and a
    sentence written here could only approximate it. In another language it is not shown, because a page speaks one
    language and that text is Arabic.
    """
    index = {"ar": 0, "en": 1, "zh": 2}.get(language or "ar", 0)
    code = str(reason or "").strip()
    if index == 0 and isinstance(detail, str) and detail.strip():
        # The server's own sentence is the exact rule, but it is written as a complaint about a value; in a notice it has
        # to read as a refused send. The step is added only for a reason this device can clear (16 Dec 2026).
        text = detail.strip()[:MAX_DETAIL].rstrip()
        if not text.endswith((".", "!", "؟", "،")):
            text += "."
        if code in DEVICE_CAN_FIX:
            text += " صحّح القيمة من الجهاز وأعد الإرسال."
        return f"رُفض آخر إرسال: {text}"
    texts = REFUSAL_SENTENCES.get(code)
    return (texts or REFUSAL_GENERIC)[index]


def sync_now_router(templates, runner: SyncRunner):
    router = APIRouter()

    @router.get("/sync/now")
    def page(request: Request, admin: AdminAccount = Depends(require_attendance_write)):
        snap = runner.snapshot()
        message = request.session.pop("sync_now_result", None)
        last_kind = snap["last_kind"]
        from app.sync_labels import record_label
        response = templates.TemplateResponse(request=request, name="sync_now.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), last_ok=_clock(snap["last_ok"]),
            last_kind=last_kind, unsent=snap["unsent"], next_run=_clock(snap["next_run"]),
            refusal_sentence=(refusal_sentence(snap.get("last_reason"), getattr(request.state, "language", "ar"),
                                               detail=snap.get("last_detail"))
                              if last_kind == "refused" else None),
            refusal_record=(record_label(*snap["last_record"], getattr(request.state, "language", "ar"))
                            if last_kind == "refused" and snap.get("last_record") else None),
            pressed=message if message in ("applied", "partial", "refused", "network", "attention", "setup", "busy")
            else None))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.post("/sync/now/refresh", dependencies=[Depends(csrf_protect)])
    def refresh(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_attendance_write)):
        """The button that clears the permission-definition banner: send pending work, then pull everything again."""
        db.add(AuditLog(actor=admin.username[:80], action="sync_scope_refresh_pressed", entity_type="sync_device",
                        entity_id="self"))
        db.commit()
        request.session["sync_now_result"] = runner.refresh_scope()
        return RedirectResponse("/sync/now", status_code=303)

    @router.post("/sync/now", dependencies=[Depends(csrf_protect)])
    def press(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_attendance_write)):
        db.add(AuditLog(actor=admin.username[:80], action="sync_now_pressed", entity_type="sync_device", entity_id="self"))
        db.commit()
        request.session["sync_now_result"] = runner.run_once()
        return RedirectResponse("/sync/now", status_code=303)

    return router


def register_sync_now_routes(app, templates, settings, runner: SyncRunner) -> bool:
    """Only a secondary device with sync enabled has these routes."""
    if not serves_auto_sync(settings):
        return False
    app.include_router(sync_now_router(templates, runner))
    return True

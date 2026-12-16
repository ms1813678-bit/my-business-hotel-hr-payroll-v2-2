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



# What the person at this device reads when main refused the last session. One sentence per reason the device can be
# given, in the page's own language, in words an employee can act on: the generic "tell the HR manager" told nobody what
# was wrong (16 Dec 2026). The refused row's entity and field are not in the device's state, so they are not named here;
# the administrator's screen names them.
REFUSAL_SENTENCES = {
    "employee_edit_not_allowed": (
        "رُفض هذا السجل: الحقل الذي عُدّل يُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية ليعدّله من عنده.",
        "This record was refused: the field that changed is edited on the main device only. Tell the HR manager to make "
        "the change there.",
        "此记录被拒绝：所修改的字段只能在主设备上修改。请通知人力资源经理在主设备上修改。"),
    "leave_authorship_not_allowed": (
        "رُفض طلب الإجازة: بيانات ملكية الطلب (مَن سجّله) لا تُعدَّل من الجهاز. أبلغ مدير الموارد البشرية.",
        "The leave request was refused: who recorded it is not changed from a device. Tell the HR manager.",
        "请假申请被拒绝：登记人信息不能在设备上修改。请通知人力资源经理。"),
    "field_not_synced": (
        "رُفض السجل: أحد الحقول المرسلة لا تتم مزامنتها. أبلغ مدير الموارد البشرية.",
        "The record was refused: one of the fields sent does not sync. Tell the HR manager.",
        "此记录被拒绝：所发送的字段之一不参与同步。请通知人力资源经理。"),
    "delete_not_allowed": (
        "رُفض الحذف: هذا النوع من السجلات لا يُحذف من الجهاز. أبلغ مدير الموارد البشرية.",
        "The delete was refused: this kind of record is not deleted from a device. Tell the HR manager.",
        "删除被拒绝：此类记录不能在设备上删除。请通知人力资源经理。"),
    "insurance_fields_main_only": (
        "رُفض السجل: حقول التأمينات تُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية.",
        "The record was refused: insurance fields are edited on the main device only. Tell the HR manager.",
        "此记录被拒绝：保险字段只能在主设备上修改。请通知人力资源经理。"),
    "salary_notice_not_editable": (
        "رُفض التعديل: إشعار الراتب يُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية.",
        "The change was refused: a salary notice is edited on the main device only. Tell the HR manager.",
        "修改被拒绝：薪资通知只能在主设备上修改。请通知人力资源经理。"),
    "not_editable": (
        "رُفض السجل: الحقل الذي عُدّل يُعدَّل من الجهاز الرئيسي فقط. أبلغ مدير الموارد البشرية.",
        "The record was refused: the field that changed is edited on the main device only. Tell the HR manager.",
        "此记录被拒绝：所修改的字段只能在主设备上修改。请通知人力资源经理。"),
    "session_not_acceptable": (
        "رُفض الإرسال: حزمة تعديلات هذا الجهاز غير مقبولة. أعد المزامنة، وإن تكرر أبلغ مدير الموارد البشرية.",
        "The send was refused: this device's batch of changes is not acceptable. Sync again, and if it repeats tell the "
        "HR manager.",
        "发送被拒绝：此设备的修改批次不被接受。请重新同步，若再次出现请通知人力资源经理。"),
    "incomplete_record": (
        "رُفض الإرسال: السجل المرتبط بهذه التعديلات ناقص في الجهاز الرئيسي. أبلغ مدير الموارد البشرية ليكمله.",
        "The send was refused: the record these changes belong to is incomplete on the main device. Tell the HR manager "
        "to complete it.",
        "发送被拒绝：这些修改所属的记录在主设备上不完整。请通知人力资源经理补全。"),
}
REFUSAL_GENERIC = (
    "رُفض آخر إرسال ولم تُطبَّق التعديلات (السبب: {code}). أبلغ مدير الموارد البشرية.",
    "The last send was refused and the changes were not applied (reason: {code}). Tell the HR manager.",
    "上次发送被拒绝，修改未生效（原因：{code}）。请通知人力资源经理。")


def refusal_sentence(reason, language):
    """The sentence for a refusal reason in the page's language; a reason with no sentence still names its code."""
    index = {"ar": 0, "en": 1, "zh": 2}.get(language or "ar", 0)
    code = str(reason or "").strip()
    texts = REFUSAL_SENTENCES.get(code)
    if texts is None:
        return REFUSAL_GENERIC[index].format(code=code or "-")
    return texts[index]


def sync_now_router(templates, runner: SyncRunner):
    router = APIRouter()

    @router.get("/sync/now")
    def page(request: Request, admin: AdminAccount = Depends(require_attendance_write)):
        snap = runner.snapshot()
        message = request.session.pop("sync_now_result", None)
        last_kind = snap["last_kind"]
        response = templates.TemplateResponse(request=request, name="sync_now.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), last_ok=_clock(snap["last_ok"]),
            last_kind=last_kind, unsent=snap["unsent"], next_run=_clock(snap["next_run"]),
            refusal_sentence=(refusal_sentence(snap.get("last_reason"), getattr(request.state, "language", "ar"))
                              if last_kind == "refused" else None),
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

# ruff: noqa: B008
"""Step 3 screen (mockup 2, as relayed by the lead): what a device pushed and main refused after a restore. Main device only,
system admin only. Names only: the list shows what kind of record and which field, never an old or new value.

Writer defaults, not owner decisions:
- the record column shows the kind of record and, for an employee, department or leave type, that record's CURRENT name read from
  main's own table by uid (the mockup shows an employee name). Nothing the device sent is ever shown. A record main does not have
  shows only the kind.
- the mockup's single button marks the whole refusal as entered by hand (status open to reviewed); the per-line tag follows it.
- the mockup's 'pair a new device in its place' button is a link to the pairing screen (/sync/devices/replace/<device_id>,
  sync_device_pair_routes.py)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import i18n
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_staff_write
from app.models import AdminAccount, AuditLog, Department, Employee, LeaveType
from app.sync_pull_routes import serves_devices
from app.sync_refused_pushes import RESTORE_REASONS, mark_reviewed, open_refused_pushes

SHOW_ROWS = 200          # per refusal; the rest is counted, not listed
# What the administrator does next, by the reason the push was refused for. A restore refusal keeps its own sentence; the
# other reasons used to reach this screen as nothing at all, so every one of them now names the step that unsticks the
# device (Main, 10 Dec 2026). A reason with no sentence here still shows, with the code, and the generic step.
RESTORE_TEXT = "رُفض بعد استرجاع نسخة احتياطية"
REASON_TEXT = {
    "incomplete_record": "الجهاز أرسل تعديلات والسجل المرتبط بها ناقص في الرئيسي. أكمل السجل الناقص في الرئيسي ثم أعد الإرسال من الجهاز.",
    "repair_required": "الرئيسي في وضع إصلاح ولا يقبل تعديلات الأجهزة حتى ينتهي. أنهِ الإصلاح ثم أعد الإرسال من الجهاز.",
    "session_not_acceptable": "حزمة تعديلات الجهاز غير مقبولة (سلسلة الأرقام أو تعريف الجلسة غير مطابق). أعد المزامنة من الجهاز، وإن تكرر اربط الجهاز من جديد.",
    "not_editable": "الحقل الذي عدّله الجهاز يُعدَّل من الرئيسي فقط. أدخل التعديل على الرئيسي ثم أعد المزامنة.",
    "body_not_acceptable": "الجهاز أرسل حزمة بصيغة غير مقبولة. حدّث برنامج الجهاز ثم أعد الإرسال.",
}
GENERIC_TEXT = ("رفض الرئيسي تعديلات هذا الجهاز، ولم تُطبَّق. أدخلها يدويا من الشاشة، أو أصلح السبب "
                "وأعد الإرسال من الجهاز.")
KIND_LABELS = {"employees": "موظف", "departments": "قسم", "leave_types": "نوع إجازة", "leave_records": "طلب إجازة",
               "salary_change_notices": "تعديل راتب"}
FIELD_LABELS = {"full_name": "الاسم", "start_date": "تاريخ البداية", "end_date": "تاريخ النهاية", "status": "الحالة",
                "name": "الاسم", "name_ar": "الاسم", "nationality": "الجنسية", "department_id": "القسم", "position": "الوظيفة"}
_NAME_SOURCES = {"employees": (Employee, "full_name"), "departments": (Department, "name"), "leave_types": (LeaveType, "name_ar")}


def _record(db, entity, uid, op):
    """(kind label, current name on main or None, is a new record)."""
    source = _NAME_SOURCES.get(entity)
    name = None
    if source is not None:
        model, column = source
        name = db.scalar(select(getattr(model, column)).where(model.sync_uid == uid))
    return KIND_LABELS.get(entity, entity), name, (op == "create" and not name)


def sync_refused_router(templates):
    router = APIRouter()

    def next_step(reason, language):
        """The sentence the administrator acts on, in the page's own language. A restore refusal keeps its own line."""
        if reason in RESTORE_REASONS:
            return ""
        return i18n.translate_text(REASON_TEXT.get(reason) or GENERIC_TEXT, language)

    @router.get("/sync/refused")
    def page(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        language = getattr(request.state, "language", None) or "ar"
        items = []
        for head, rows in open_refused_pushes(db):
            lines = []
            for i, r in enumerate(rows[:SHOW_ROWS]):
                kind, name, new = _record(db, r.entity, r.uid, r.op)
                lines.append(dict(n=i + 1, kind=kind, name=name, new=new,
                                  field=FIELD_LABELS.get(r.field, r.field if r.field != "*" else "-")))
            items.append(dict(id=head.id, device_id=head.device_id, lines=lines, more=max(0, len(rows) - SHOW_ROWS),
                              reason=head.reason, restore=head.reason in RESTORE_REASONS,
                              reason_text=next_step(head.reason, language)))
        response = templates.TemplateResponse(request=request, name="sync_refused.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), items=items))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.post("/sync/refused/{push_id}/reviewed", dependencies=[Depends(csrf_protect)])
    def reviewed(push_id: int, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        if not 1 <= push_id <= 2 ** 62:        # a number the database cannot hold is 'nothing to review', never a 500
            raise HTTPException(status_code=404, detail="nothing to review")
        try:
            head = mark_reviewed(db, push_id=push_id, reviewed_by=admin.username)
        except ValueError:
            db.rollback()
            raise HTTPException(status_code=404, detail="nothing to review") from None
        db.add(AuditLog(actor=admin.username[:80], action="sync_refused_push_reviewed", entity_type="sync_device",
                        entity_id=head.device_id[:80], new_value="record %d" % head.id))
        db.commit()
        return RedirectResponse("/sync/refused", status_code=303)

    return router


def register_sync_refused_routes(app, templates, settings) -> bool:
    if not serves_devices(settings):
        return False
    app.include_router(sync_refused_router(templates))
    return True

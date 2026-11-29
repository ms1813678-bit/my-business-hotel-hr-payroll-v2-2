# ruff: noqa: B008
"""Job applications (Personal History Form), ledger items 11أ and 11ب, 11ت.

system_admin only on every route (writer default: applicant data is personal; there is no separate HR role in this
system, so the strictest existing role is used). Real CSRF on every POST. Audit rows record only the action, the
application id and the new status: never applicant data. Nothing here calls any AI module or any network service.
Decided (Mo, WhatsApp 2026-11-30 00:15, wamid ...QTU3MzI5MzE2ODBBRUM2NjY0MTREMTI2QTQ2RDZCRDIA): the form is only printed or exported and is not linked to anything. No employee link, no convert button.
"""
import json
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select

from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_system_admin
from app.i18n import translate_text
from app.job_application import (
    BLANK_FILENAME, LEVELS, MARITAL, SECTIONS, STATUSES, TEXT_FIELDS, ApplicationDataError, filename, from_form,
    from_storage, render_blank_docx, render_docx, to_storage)
from app.models import AdminAccount, AuditLog, JobApplication, utcnow

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
GENERIC_ERROR = "تعذر حفظ الطلب. راجع الحقول المطلوبة وصيغة الأرقام والبريد."
_ARABIC = re.compile("[\u0600-\u06ff]")


def job_application_router(templates):
    router = APIRouter()

    def audit(db, admin, action, application_id, detail=None):
        db.add(AuditLog(actor=admin.username, action=action, entity_type="job_application",
                        entity_id=str(application_id), new_value=detail))

    def page_values(data=None):
        """Prefill for the form: plain text fields plus each table padded to its row limit."""
        stored = to_storage(data) if data is not None else {}
        values = {name: stored.get(name, "") for name in TEXT_FIELDS}
        rows = {}
        for name, (fields, _key, limit) in SECTIONS.items():
            existing = stored.get(name, [])
            rows[name] = [dict(zip(fields, existing[i])) if i < len(existing) else {f: "" for f in fields}
                          for i in range(limit)]
        skills = list(stored.get("skills", []))
        return values, rows, skills + [""] * (3 - len(skills))

    def render_form(request, admin, application=None, data=None, error=None, status_code=200):
        values, rows, skills = page_values(data)
        language = getattr(request.state, "language", "ar")
        shown = None
        if error:
            shown = translate_text(error, language)
            if language != "ar" and _ARABIC.search(shown):
                shown = translate_text(GENERIC_ERROR, language)
        response = templates.TemplateResponse(request=request, name="job_application_form.html", context={
            "admin": admin.username, "csrf_token": get_csrf_token(request), "application": application,
            "values": values, "rows": rows, "skills": skills, "error": shown, "marital": MARITAL,
            "levels": LEVELS, "statuses": STATUSES}, status_code=status_code)
        response.headers["Cache-Control"] = "no-store"
        return response

    def get_application(db, application_id):
        application = db.get(JobApplication, application_id)
        if application is None:
            raise HTTPException(404, "الطلب غير موجود.")
        return application

    @router.get("/applications")
    def applications_list(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        with SessionLocal() as db:
            items = db.scalars(select(JobApplication).order_by(JobApplication.id.desc()).limit(500)).all()
            rows = [{"id": a.id, "name": f"{a.first_name} {a.father_name}", "mobile": a.mobile,
                     "status": a.status, "created_at": a.created_at} for a in items]
        response = templates.TemplateResponse(request=request, name="job_applications.html", context={
            "admin": admin.username, "csrf_token": get_csrf_token(request), "applications": rows})
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/applications/new")
    def application_new(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        return render_form(request, admin)

    @router.post("/applications", dependencies=[Depends(csrf_protect)])
    async def application_create(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        form = await request.form()
        try:
            data = from_form(form)
        except ApplicationDataError as exc:
            return render_form(request, admin, error=str(exc), status_code=400)
        with SessionLocal() as db:
            application = JobApplication(first_name=data.first_name, father_name=data.father_name,
                                         mobile=data.mobile, data=to_storage(data), created_by=admin.username)
            db.add(application)
            db.flush()
            audit(db, admin, "job_application_created", application.id)
            db.commit()
            new_id = application.id
        return RedirectResponse(f"/applications/{new_id}?saved=1", status_code=303)

    @router.get("/applications/blank.docx")
    def application_blank_download(admin: AdminAccount = Depends(require_system_admin)):
        """The empty printable form. Declared before /applications/{application_id} so the word 'blank.docx'
        is never parsed as an id. No applicant data is involved; the audit row records the export only."""
        with SessionLocal() as db:
            audit(db, admin, "job_application_blank_exported", "-")
            db.commit()
        body = render_blank_docx()
        return Response(body, media_type=DOCX_TYPE, headers={
            "Content-Disposition": "attachment; filename=\"application-blank.docx\"; filename*=UTF-8''" + quote(BLANK_FILENAME),
            "Cache-Control": "no-store"})

    @router.get("/applications/{application_id}")
    def application_view(request: Request, application_id: int, admin: AdminAccount = Depends(require_system_admin)):
        with SessionLocal() as db:
            application = get_application(db, application_id)
            data = from_storage(application.data)
            info = {"id": application.id, "status": application.status}
        response = render_form(request, admin, application=info, data=data)
        return response

    @router.post("/applications/{application_id}", dependencies=[Depends(csrf_protect)])
    async def application_update(request: Request, application_id: int,
                                 admin: AdminAccount = Depends(require_system_admin)):
        form = await request.form()
        try:
            data = from_form(form)
        except ApplicationDataError as exc:
            with SessionLocal() as db:
                info = {"id": application_id, "status": get_application(db, application_id).status}
            return render_form(request, admin, application=info, error=str(exc), status_code=400)
        with SessionLocal() as db:
            application = get_application(db, application_id)
            application.first_name, application.father_name, application.mobile = (
                data.first_name, data.father_name, data.mobile)
            application.data = to_storage(data)
            application.updated_by, application.updated_at = admin.username, utcnow()
            audit(db, admin, "job_application_updated", application.id)
            db.commit()
        return RedirectResponse(f"/applications/{application_id}?saved=1", status_code=303)

    @router.post("/applications/{application_id}/status", dependencies=[Depends(csrf_protect)])
    async def application_status(request: Request, application_id: int,
                                 admin: AdminAccount = Depends(require_system_admin)):
        form = await request.form()
        status = str(form.get("status", ""))
        if status not in STATUSES:
            raise HTTPException(400, "حالة الطلب غير صالحة.")
        with SessionLocal() as db:
            application = get_application(db, application_id)
            application.status = status
            application.updated_by, application.updated_at = admin.username, utcnow()
            audit(db, admin, "job_application_status", application.id, json.dumps({"status": status}))
            db.commit()
        return RedirectResponse(f"/applications/{application_id}?saved=1", status_code=303)

    @router.get("/applications/{application_id}/form.docx")
    def application_download(application_id: int, admin: AdminAccount = Depends(require_system_admin)):
        with SessionLocal() as db:
            application = get_application(db, application_id)
            data = from_storage(application.data)
            audit(db, admin, "job_application_exported", application.id)
            db.commit()
        body = render_docx(data)
        name = filename(data)
        return Response(body, media_type=DOCX_TYPE, headers={
            "Content-Disposition": "attachment; filename=\"application.docx\"; filename*=UTF-8''" + quote(name),
            "Cache-Control": "no-store"})

    return router

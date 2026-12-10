# ruff: noqa: B008
"""Direct print routes. Registered only when DIRECT_PRINT_ENABLED=true. Any signed-in role may print what it can already download.

POST /print/stage     multipart file + csrf_token: stage one PDF/DOCX/XLSX (content-checked), answer {"confirm_url": ...}
GET  /print/confirm/T the ONE confirm page: document name, type, printer list; nothing prints from a GET
POST /print/confirm/T csrf: print on the chosen printer, write an audit row (title, printer, type; never the content)
POST /print/cancel/T  csrf: discard the staged file
The staged file only ever comes from the signed-in browser session that fetched the export; no route prints a server path."""

from fastapi import APIRouter, Depends, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import direct_print
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import get_current_admin
from app.models import AdminAccount, AuditLog


def direct_print_router(templates):
    router = APIRouter()

    def _render(request, admin, **ctx):
        response = templates.TemplateResponse(request=request, name="print_confirm.html", context=dict(
            admin=admin.username, csrf_token=get_csrf_token(request), **ctx))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.post("/print/stage", dependencies=[Depends(csrf_protect)])
    async def stage(request: Request, file: UploadFile, admin: AdminAccount = Depends(get_current_admin)):
        data = await file.read(direct_print.MAX_BYTES + 1)
        try:
            token = direct_print.stage(data, file.filename, admin_id=admin.id)
        except direct_print.PrintError as exc:
            return JSONResponse({"error": exc.code}, status_code=400)
        return JSONResponse({"confirm_url": f"/print/confirm/{token}"})

    @router.get("/print/confirm/{token}")
    def confirm_page(request: Request, token: str, admin: AdminAccount = Depends(get_current_admin)):
        job = direct_print.load(token, admin_id=admin.id)
        if job is None:
            return _render(request, admin, job=None, token=token, printers=[], error="unknown")
        printers = direct_print.list_printers()
        return _render(request, admin, job=job, token=token, printers=printers,
                       error=None if printers else "no_printers")

    @router.post("/print/confirm/{token}", dependencies=[Depends(csrf_protect)])
    async def confirm(request: Request, token: str, db: Session = Depends(get_db),
                      admin: AdminAccount = Depends(get_current_admin)):
        form = await request.form()
        printer = str(form.get("printer") or "")
        job = direct_print.load(token, admin_id=admin.id)
        if job is None:
            # The ownership check above is the only one that carries the admin: send() reloads the job without it, so a
            # posted token belonging to another admin used to print and record under whoever posted it (review,
            # 10 Dec 2026). A token that is not this admin's is never sent.
            return _render(request, admin, job=None, token=token, printers=[], error="unknown")
        try:
            done = direct_print.send(token, printer)
        except direct_print.PrintError as exc:
            # A job that already printed offers no printer list: the page says so instead of showing a dead button.
            printers = [] if exc.code == "printed" or not job else direct_print.list_printers()
            return _render(request, admin, job=job, token=token, printers=printers, error=exc.code)
        db.add(AuditLog(actor=admin.username[:80], action="direct_print", entity_type="document", entity_id=token[:8],
                        new_value=f"name={done['name']}; type={done['kind']}; printer={done['printer']}"[:500]))
        db.commit()
        return _render(request, admin, job=job, token=token, printers=[], error=None, done=done)

    @router.post("/print/cancel/{token}", dependencies=[Depends(csrf_protect)])
    def cancel(token: str, admin: AdminAccount = Depends(get_current_admin)):
        if direct_print.load(token, admin_id=admin.id) is None:
            return RedirectResponse("/", status_code=303)
        direct_print.discard(token)
        return RedirectResponse("/", status_code=303)

    return router


def register_direct_print_routes(app, templates, settings) -> bool:
    if not getattr(settings, "direct_print_enabled", False):
        return False
    app.include_router(direct_print_router(templates))
    return True

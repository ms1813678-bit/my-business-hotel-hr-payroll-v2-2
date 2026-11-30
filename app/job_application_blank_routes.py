"""Print-only blank job application form (ledger item 11).

One logged-in download: GET /applications/blank.docx?lang=ar|en|zh. The form is built in memory by
app/forms_job_application.py for the applicant to fill by hand. It reads and writes nothing in the
database, stores no applicant data and has no CSRF/audit side effect (a GET with no state change).
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from app import forms_job_application as form
from app.dependencies import get_current_admin

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def blank_form_router():
    router = APIRouter()

    @router.get("/applications/blank.docx")
    def blank_application_docx(request: Request, lang: str | None = None, admin=Depends(get_current_admin)):
        language = lang if lang is not None else getattr(request.state, "language", "ar")
        if language not in form.LANGUAGES:
            raise HTTPException(status_code=400, detail="Unsupported language.")
        return Response(
            content=form.build_blank_form(language),
            media_type=DOCX_TYPE,
            headers={"Content-Disposition": f'attachment; filename="{form.blank_form_filename(language)}"',
                     "Cache-Control": "no-store"},
        )

    return router

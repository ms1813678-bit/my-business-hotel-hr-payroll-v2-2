# ruff: noqa: B008
"""Salary advance request form (طلب سلفة), print only: a blank sheet or one recorded request.

HR manager and finance manager (the roles that already open the advances screen). A GET with one audit row and no other
write: printing never creates, approves, pays or changes an advance, a balance or a payroll value.
The sheet is the one AR+ZH sheet in the Arabic and Chinese UIs and the same sheet in English in the English UI (Mo,
5 Dec 2026 18:36, through Main); the UI language also chooses the names (Arabic UI the Arabic name, EN and ZH UIs the
Latin-letter name).
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app import forms_advance
from app.db import get_db
from app.dependencies import require_payroll_access
from app.form_layout import ONE_SHEET_REFUSED as form_layout_one_sheet_refused, one_sheet_refusal, render_form
from app.models import AdminAccount, AuditLog


logger = logging.getLogger(__name__)

# The approved generic refusal (already in the catalog in all three languages). Mo's own sentence for a form that
# does not fit one sheet is not decided yet, so the page says this one; both the sentence and the field name it will
# have to carry are built in one place, app/form_layout.one_sheet_refusal (Main, 7 Dec 2026).
ONE_SHEET_REFUSED = form_layout_one_sheet_refused


def render_one_sheet(doc, language: str) -> bytes:
    """Render the sheet, or refuse on the page instead of raising a server error (Main, 6 Dec 2026)."""
    try:
        return render_form(doc, language)
    except ValueError:
        detail, field = one_sheet_refusal(doc)
        logger.warning("advance form refused: %s", field)
        # The refusal answers in the language of the page that asked (Main, 7 Dec 2026, item R): the middleware does
        # not translate a JSON detail, so an English user was getting the Arabic sentence.
        from app.i18n import translate_text
        raise HTTPException(status_code=400, detail=translate_text(detail, language))


def sheet_language(language: str) -> str:
    """Arabic and Chinese UIs print the AR+ZH sheet, the English UI the English sheet (Mo, 5 Dec 2026 18:36)."""
    return language if language in ("ar", "en", "zh") else "ar"


def advance_form_router():
    router = APIRouter()

    def pdf_response(content, filename):
        return Response(content=content, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{filename}"', "Cache-Control": "no-store"})

    @router.get("/advances/form.pdf")
    def blank_advance_form(request: Request, db: Session = Depends(get_db),
                           admin: AdminAccount = Depends(require_payroll_access)):
        language = getattr(request.state, "language", "ar")
        doc = forms_advance.build_advance_form(None, sheet_language(language))
        content = render_one_sheet(doc, sheet_language(language))  # render first: no "printed" audit row for a sheet that failed to render
        db.add(AuditLog(actor=admin.username, action="advance_form_printed", entity_type="advance_form",
                        entity_id="blank", new_value=f"language={language}", reason="Blank advance request form printed"))
        db.commit()
        return pdf_response(content, "advance-request-blank.pdf")

    @router.get("/advances/{request_id}/form.pdf")
    def advance_form(request_id: int, request: Request, db: Session = Depends(get_db),
                     admin: AdminAccount = Depends(require_payroll_access)):
        language = getattr(request.state, "language", "ar")
        data = forms_advance.load_advance_form_data(db, request_id, sheet_language(language))
        if data is None:
            raise HTTPException(status_code=404, detail="طلب السلفة غير موجود.")
        doc = forms_advance.build_advance_form(data, sheet_language(language))
        content = render_one_sheet(doc, sheet_language(language))  # render first: no "printed" audit row for a sheet that failed to render
        db.add(AuditLog(actor=admin.username, action="advance_form_printed", entity_type="advance_request",
                        entity_id=str(request_id), new_value=f"language={language}",
                        reason="Advance request form printed"))
        db.commit()
        return pdf_response(content, f"advance-request-{request_id}.pdf")

    return router

# ruff: noqa: B008
"""Salary advance request form (طلب سلفة), print only: a blank sheet or one recorded request.

HR manager and finance manager (the roles that already open the advances screen). A GET with one audit row and no other
write: printing never creates, approves, pays or changes an advance, a balance or a payroll value.
The sheet language follows the UI language: Arabic and Chinese give the AR+ZH sheet, English the English sheet.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app import forms_advance
from app.db import get_db
from app.dependencies import require_payroll_access
from app.form_layout import render_form
from app.models import AdminAccount, AuditLog


def advance_form_router():
    router = APIRouter()

    def pdf_response(content, filename):
        return Response(content=content, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{filename}"', "Cache-Control": "no-store"})

    @router.get("/advances/form.pdf")
    def blank_advance_form(request: Request, db: Session = Depends(get_db),
                           admin: AdminAccount = Depends(require_payroll_access)):
        language = getattr(request.state, "language", "ar")
        doc = forms_advance.build_advance_form(None, language)
        content = render_form(doc, language)  # render first: no "printed" audit row for a sheet that failed to render
        db.add(AuditLog(actor=admin.username, action="advance_form_printed", entity_type="advance_form",
                        entity_id="blank", new_value=f"language={language}", reason="Blank advance request form printed"))
        db.commit()
        return pdf_response(content, "advance-request-blank.pdf")

    @router.get("/advances/{request_id}/form.pdf")
    def advance_form(request_id: int, request: Request, db: Session = Depends(get_db),
                     admin: AdminAccount = Depends(require_payroll_access)):
        language = getattr(request.state, "language", "ar")
        data = forms_advance.load_advance_form_data(db, request_id, language)
        if data is None:
            raise HTTPException(status_code=404, detail="طلب السلفة غير موجود.")
        doc = forms_advance.build_advance_form(data, language)
        content = render_form(doc, language)  # render first: no "printed" audit row for a sheet that failed to render
        db.add(AuditLog(actor=admin.username, action="advance_form_printed", entity_type="advance_request",
                        entity_id=str(request_id), new_value=f"language={language}",
                        reason="Advance request form printed"))
        db.commit()
        return pdf_response(content, f"advance-request-{request_id}.pdf")

    return router

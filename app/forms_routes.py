# ruff: noqa: B008
"""HR form screens: clearance (item 9ب) and work-start receipt (9أ).

system_admin only, real CSRF. Stateless: nothing is stored and no payroll,
leave or ledger value is read or changed; HR types the values and prints.
The print page has the Arabic sheet on the front and the Chinese sheet on the back.
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app import forms_clearance, forms_print, forms_receipt
from app.csrf import csrf_protect, get_csrf_token
from app.dependencies import require_system_admin
from app.form_engine import TemplateFillError
from app.models import AdminAccount

CLEARANCE_FIELDS = ("date", "employee_name", "job_title", "national_id", "reason", "reason_other",
                    "advance_deduction", "basic_salary", "amount_received")
RECEIPT_FIELDS = ("date", "employee_name", "job_title", "national_id", "start_date")


def forms_router(templates):
    router = APIRouter()

    def page(request, admin, name, **values):
        context = dict(admin=admin, csrf_token=get_csrf_token(request), values={}, error=None,
                       reasons=[(r.value, forms_print.REASON_LABELS_AR[r]) for r in forms_clearance.ClearanceReason])
        context.update(values)
        response = templates.TemplateResponse(request=request, name=name, context=context)
        response.headers["Cache-Control"] = "no-store"
        return response

    def keep(form, fields):
        return {name: str(form.get(name, ""))[:200] for name in fields}

    def sheets_page(request, ar, zh, back):
        response = templates.TemplateResponse(request=request, name="forms_print.html",
                                              context=dict(sheets=(ar, zh), back=back))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/forms")
    def forms_index(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        return page(request, admin, "forms_index.html")

    @router.get("/forms/clearance")
    def clearance_form(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        return page(request, admin, "forms_clearance.html", values=dict(reason="resignation"))

    @router.get("/forms/receipt")
    def receipt_form(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        return page(request, admin, "forms_receipt.html")

    @router.post("/forms/clearance/print", dependencies=[Depends(csrf_protect)])
    async def clearance_print(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        form = await request.form()
        try:
            data = forms_print.parse_clearance(form)
        except forms_print.FormInputError as exc:
            return page(request, admin, "forms_clearance.html", values=keep(form, CLEARANCE_FIELDS), error=str(exc))
        return sheets_page(request, *forms_print.clearance_sheets(data), back="/forms/clearance")

    @router.post("/forms/clearance/docx", dependencies=[Depends(csrf_protect)])
    async def clearance_docx(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        form = await request.form()
        try:
            data = forms_print.parse_clearance(form)
            body = forms_clearance.render_clearance_docx(data)
        except (forms_print.FormInputError, TemplateFillError) as exc:
            return page(request, admin, "forms_clearance.html", values=keep(form, CLEARANCE_FIELDS), error=str(exc))
        name = forms_clearance.clearance_filename(data)
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name),
                                 "Cache-Control": "no-store"})

    @router.post("/forms/receipt/print", dependencies=[Depends(csrf_protect)])
    async def receipt_print(request: Request, admin: AdminAccount = Depends(require_system_admin)):
        form = await request.form()
        try:
            data = forms_print.parse_receipt(form)
        except forms_print.FormInputError as exc:
            return page(request, admin, "forms_receipt.html", values=keep(form, RECEIPT_FIELDS), error=str(exc))
        return sheets_page(request, *forms_print.receipt_sheets(data), back="/forms/receipt")

    return router

# ruff: noqa: B008
"""HR form screens: clearance (item 9ب) and work-start receipt (9أ).

system_admin only, real CSRF. Clearance: with ?employee_id=N the dues fields are prefilled from recorded
sources (app/clearance_prefill.py). The fields stay editable (HR reviews). Salary is paid by payroll, not
here. The connected screen records nothing: print and Word are refused while a debt is open and has no repayment plan,
or when debt cannot be confirmed (Mo, 30 Nov 10:36 and 10:50 as relayed by the lead). A plan is not a payment.
The typed screen without employee_id stays open and prints; it now says that the dues/debt check could not run. Nothing posts to payroll, leave or any ledger.
The print page has the Arabic sheet on the front and the Chinese sheet on the back.
"""
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app import (clearance_prefill, debt_repayment_plan, employee_debts, form_layout, forms_clearance,
                 forms_print, forms_requests)
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_staff_write
from app.form_engine import TemplateFillError
from app.models import AdminAccount, Employee

# Decision 3 keeps the typed clearance form warn-only: without an employee the
# gate cannot verify dues or debt, so it says so instead of passing silently.
NO_EMPLOYEE_WARNING = ("تنبيه: لم يُحدَّد موظف، فلا يمكن التحقق من المستحقات والدين. "
                       "الورقة تُطبع بما كُتب في الحقول.")

# The approved sentence the screen already carries for a typed amount that differs from the computed dues. Item 11
# reuses it on the server, so nothing new is written (Main, 7 Dec 2026).
DIFFERENCE_WARNING = "تنبيه: المبلغ المكتوب يختلف عن صافي المستحقات المحسوب. راجعه قبل الطباعة."

CLEARANCE_FIELDS = ("date", "employee_name", "job_title", "national_id", "reason", "reason_other",
                    "advance_deduction", "basic_salary", "amount_received",
                    "employee_name_latin", "job_title_zh")
RECEIPT_FIELDS = ("date", "employee_name", "job_title", "national_id", "start_date")


def forms_router(templates):
    router = APIRouter()

    def _page_labels(request):
        """The toolbar words in the request language, from the approved strings (no wording of the print page's own)."""
        from app.i18n import translate_text
        language = getattr(request.state, "language", "ar")
        return {"print_label": translate_text("طباعة", language), "back_label": translate_text("رجوع", language),
                # The page is not passed through translate_html (its sheet must stay Arabic with Chinese beneath), so
                # the refusal it can show in the toolbar is translated here (Main, 7 Dec 2026, item Y).
                "refusal_label": translate_text("تعذر إكمال العملية.", language)}

    def page(request, admin, name, **values):
        context = dict(admin=admin, csrf_token=get_csrf_token(request), values={}, error=None,
                       reasons=[(r.value, forms_print.REASON_LABELS_AR[r]) for r in forms_clearance.ClearanceReason])
        context.update(values)
        response = templates.TemplateResponse(request=request, name=name, context=context)
        response.headers["Cache-Control"] = "no-store"
        return response

    def keep(form, fields):
        return {name: str(form.get(name, ""))[:200] for name in fields}

    def request_form_page(request, db, employee_id, builder):
        """Blank when no employee is chosen, prefilled from the employee file when one is. Nothing is stored."""
        values = {}
        employee = db.get(Employee, employee_id) if employee_id is not None else None
        if employee is not None:
            from datetime import datetime
            from app.models import CAIRO_TZ
            values = forms_requests.prefill(employee, datetime.now(CAIRO_TZ).date().isoformat(),
                                            getattr(request.state, "language", "ar"))
        return request_form_response(request, builder(values))

    def request_form_response(request, form):
        """One sheet, one field set: Arabic with Chinese beneath in those two UIs, English only in the English UI
        (Mo, 5 Dec 2026, through Main 18:36)."""
        language = getattr(request.state, "language", "ar")
        response = templates.TemplateResponse(request=request, name="forms_request_print.html",
                                              context=dict(form=form, back="/forms", english=language == "en",
                                                           **_page_labels(request)))
        response.headers["Cache-Control"] = "no-store"
        return response

    def single_sheet_page(request, sheet, back, warning=None):
        """One sheet with both languages, every statement once (Mo, 28 Nov 2026; Main 5 Dec 2026 18:34)."""
        labels = _page_labels(request)
        response = templates.TemplateResponse(request=request, name="forms_single_print.html",
                                              context=dict(sheet=sheet, back=back, warning=warning, **labels))
        response.headers["Cache-Control"] = "no-store"
        return response

    @router.get("/forms")
    def forms_index(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        return page(request, admin, "forms_index.html")

    def employee_id_of(form):
        try:
            return int(str(form.get("employee_id", "")).strip())
        except ValueError:
            return None

    def identity_of(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get("admin_session_id"),
                    session_version=request.session.get("admin_session_version"),
                    expected_epoch=getattr(request.state, "restore_epoch", None))

    def debt_open(result):
        """The gate is entered only on a computed shortfall (Mo, 30 Nov 12:31: a positive net with an open debt prints).
        Unknown net is not a shortfall here; the separate 'cannot confirm' check refuses it."""
        return result.net is not None and result.net.debt_owed_by_employee > 0

    def plan_ok(db, employee_id, result):
        shortfall = result.net.debt_owed_by_employee if result.net is not None else None
        return debt_repayment_plan.plans_cover(db, employee_id, shortfall)

    def debts_view(db, employee_id):
        return [dict(id=d.id, amount=str(employee_debts.remaining(db, d)), plan=d.repayment_plan, note=d.repayment_note or "", by=d.repayment_plan_by,
                     at=d.repayment_plan_at.date().isoformat() if d.repayment_plan_at else "")
                for d in debt_repayment_plan.open_debts(db, employee_id)]

    def clearance_view(request, admin, db, employee_id, values=None, error=None, warning=None):
        values = dict(values) if values else dict(reason="resignation")
        employee = db.get(Employee, employee_id) if employee_id is not None else None
        connected = None
        if employee is not None:
            fresh = clearance_prefill.check_leave_fresh(db, employee.id, identity_of(request, admin))
            result = clearance_prefill.prefill(db, employee.id, leave_fresh=fresh)
            if not values.get("employee_name"):
                values.update(employee_name=employee.full_name, job_title=employee.position or "",
                              national_id=employee.national_id or "",
                              employee_name_latin=employee.full_name_latin or "",
                              job_title_zh=employee.position_zh or "")
            if result.status == "complete" and not values.get("basic_salary"):
                values.update(date=result.last_work_day.isoformat(), basic_salary=str(result.basic_salary),
                              advance_deduction=str(result.advance_unrecovered))
                if result.net.net >= 0:
                    values["amount_received"] = str(result.net.net)
            if error is None and result.status != "complete":
                error = clearance_prefill.reason_ar(result.reason)
            if error is None and result.net is not None and result.net.net < 0:
                error = "المخالصة مفتوحة: السلفة أكبر من المستحقات ويوجد دين على الموظف. لم يُملأ المبلغ المستلم."
            connected = dict(employee_id=employee.id, last_work_day=result.last_work_day,
                             debt_open=debt_open(result) and not plan_ok(db, employee.id, result),
                             debts=debts_view(db, employee.id),
                             month_in_payroll=result.payroll_item_status in clearance_prefill.SETTLED_RUN_STATUSES,
                             calculated_net=None if result.net is None else str(result.net.net))
        elif employee_id is not None:
            error = clearance_prefill.reason_ar("employee_not_found")
        return page(request, admin, "forms_clearance.html", values=values, error=error, warning=warning,
                    connected=connected)

    def gate(db, form, ident):
        """For the connected screen: refuse while a debt is open or the debt cannot be confirmed.

        Returns (error, warning). Decision 3 keeps typed amounts warn-only, so a
        form with no employee still prints; it only says that the check could not
        run, instead of skipping the gate silently.
        """
        raw = form.get("employee_id")
        if raw is None or str(raw) == "":
            return None, NO_EMPLOYEE_WARNING
        employee_id = employee_id_of(form)
        if employee_id is None:
            return "الموظف غير صالح.", None
        employee = db.get(Employee, employee_id)
        end = clearance_prefill.last_service_end(db, employee_id) if employee else None
        if employee is None or end is None:
            return clearance_prefill.reason_ar("last_work_day_not_recorded"), None
        result = clearance_prefill.prefill(db, employee_id,
                                           leave_fresh=clearance_prefill.check_leave_fresh(db, employee_id, ident))
        if debt_open(result) and not plan_ok(db, employee_id, result):
            return "المخالصة مفتوحة: على الموظف دين. لا تُطبع ورقة إخلاء الطرف النهائية حتى تحديد طريقة السداد.", None
        if result.status != "complete":
            return "تعذر التأكد من المستحقات والدين. أكمل بيانات المصدر قبل الطباعة.", None
        return None, amount_warning(form, result)

    def amount_warning(form, result):
        """Warn, never block, when the typed amount differs from the computed dues (Main, 7 Dec 2026, batch 50 item 11).

        A computed net below zero reaches the same sentence: the clerk cannot type a negative received amount, so the
        sheet is signed on an invented figure unless the difference is put in front of them. The clerk proceeds knowingly.
        """
        computed = None if result.net is None else result.net.net
        if computed is None:
            return None
        typed = str(form.get("amount_received", "")).strip()
        try:
            typed_amount = Decimal(typed) if typed else None
        except (InvalidOperation, ValueError):
            return DIFFERENCE_WARNING
        if typed_amount is None:
            return None
        if typed_amount != Decimal(str(computed)).quantize(Decimal("0.01")):
            return DIFFERENCE_WARNING
        return None

    def connected_form(db, form, ident):
        """(blocked message or None, warning or None, form dict). The paper prints what was posted; nothing is recorded."""
        error, warning = gate(db, form, ident)
        return error, warning, dict(form)

    @router.get("/forms/clearance")
    def clearance_form(request: Request, employee_id: int | None = None, db: Session = Depends(get_db),
                       admin: AdminAccount = Depends(require_staff_write)):
        return clearance_view(request, admin, db, employee_id)

    @router.post("/forms/clearance/repayment-plan", dependencies=[Depends(csrf_protect)])
    async def clearance_repayment_plan(request: Request, db: Session = Depends(get_db),
                                       admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        employee_id = employee_id_of(form)
        try:
            if employee_id is None or db.get(Employee, employee_id) is None:
                raise debt_repayment_plan.PlanError("الموظف غير صالح.")
            try:
                debt_id = int(str(form.get("debt_id", "")).strip())
            except ValueError:
                raise debt_repayment_plan.PlanError("الدين غير موجود لهذا الموظف.")
            debt_repayment_plan.set_plan(db, employee_id=employee_id, debt_id=debt_id, plan=str(form.get("plan", "")),
                                         note=str(form.get("note", "")), actor=admin.username)
            db.commit()
        except debt_repayment_plan.PlanError as exc:
            db.rollback()
            return clearance_view(request, admin, db, employee_id, error=str(exc))
        return RedirectResponse(f"/forms/clearance?employee_id={employee_id}", status_code=303)

    @router.get("/forms/clearance/blank")
    def clearance_blank(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        return single_sheet_page(request, forms_print.blank_clearance_single_sheet(), back="/forms")

    @router.get("/forms/overtime")
    def overtime_form(request: Request, employee_id: int | None = None, db: Session = Depends(get_db),
                      admin: AdminAccount = Depends(require_staff_write)):
        return request_form_page(request, db, employee_id, forms_requests.overtime_form)

    @router.get("/forms/permission")
    def permission_form(request: Request, employee_id: int | None = None, db: Session = Depends(get_db),
                        admin: AdminAccount = Depends(require_staff_write)):
        return request_form_page(request, db, employee_id, forms_requests.permission_form)

    @router.get("/forms/leave")
    def leave_form(request: Request, employee_id: int | None = None, leave_id: int | None = None,
                   db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        """Blank, prefilled from the employee, or filled from a draft leave record (balance before and after)."""
        from datetime import datetime
        from sqlalchemy import select
        from app.leave_ledger_read import ledger_balance
        from app.models import CAIRO_TZ, LeaveRecord, LeaveType
        types = db.scalars(select(LeaveType).where(LeaveType.active.is_(True)).order_by(LeaveType.id)).all()
        today = datetime.now(CAIRO_TZ).date().isoformat()
        if leave_id is None:
            employee = db.get(Employee, employee_id) if employee_id is not None else None
            language = getattr(request.state, "language", "ar")
            values = forms_requests.prefill(employee, today, language) if employee is not None else {}
            return request_form_response(request, forms_requests.leave_form(values, types))
        record = db.get(LeaveRecord, leave_id)
        if record is None or record.status != "draft":
            raise HTTPException(404, "سجل الإجازة غير موجود أو ليس مسودة.")
        employee = db.get(Employee, record.employee_id)
        leave_type = db.get(LeaveType, record.leave_type_id)
        before = ledger_balance(db, employee.id, leave_type.id) if leave_type.tracks_balance else None
        values = forms_requests.leave_values(employee, record, leave_type, before, today,
                                             getattr(request.state, "language", "ar"))
        return request_form_response(request, forms_requests.leave_form(values, types, selected=leave_type.name_ar))

    @router.get("/forms/receipt")
    def receipt_form(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        return page(request, admin, "forms_receipt.html")

    @router.post("/forms/clearance/print", dependencies=[Depends(csrf_protect)])
    async def clearance_print(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        blocked, warning, form = connected_form(db, form, identity_of(request, admin))
        if blocked:
            return clearance_view(request, admin, db, employee_id_of(form), values=keep(form, CLEARANCE_FIELDS), error=blocked)
        try:
            data = forms_print.parse_clearance(form)
        except forms_print.FormInputError as exc:
            return page(request, admin, "forms_clearance.html", values=keep(form, CLEARANCE_FIELDS), error=str(exc))
        return single_sheet_page(request, forms_print.clearance_single_sheet(data), back="/forms/clearance", warning=warning)

    @router.post("/forms/clearance/docx", dependencies=[Depends(csrf_protect)])
    async def clearance_docx(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        blocked, warning, form = connected_form(db, form, identity_of(request, admin))
        if blocked:
            return clearance_view(request, admin, db, employee_id_of(form), values=keep(form, CLEARANCE_FIELDS), error=blocked)
        # The warning used to be dropped on this path (Main, 7 Dec 2026, batch 50 item 10): it is shown on the page and
        # the clerk presses download again, knowing what they are printing.
        if warning and str(form.get("confirm_download", "")) != "1":
            return clearance_view(request, admin, db, employee_id_of(form), values=keep(form, CLEARANCE_FIELDS),
                                  warning=warning)
        try:
            data = forms_print.parse_clearance(form)
            # The Word document is the same sheet, so it gets the same one-page check the print page runs instead of
            # spilling onto a second page (Main, 7 Dec 2026, batch 50 item 10).
            sheet = forms_print.clearance_single_sheet(data)
            try:
                form_layout.render_form(sheet, "ar")
            except ValueError:
                detail, _field = form_layout.one_sheet_refusal(sheet)
                raise forms_print.FormInputError(detail)
            body = forms_clearance.render_clearance_docx(data)
        except (forms_print.FormInputError, TemplateFillError) as exc:
            return page(request, admin, "forms_clearance.html", values=keep(form, CLEARANCE_FIELDS), error=str(exc))
        name = forms_clearance.clearance_filename(data)
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name),
                                 "Cache-Control": "no-store"})

    @router.post("/forms/receipt/print", dependencies=[Depends(csrf_protect)])
    async def receipt_print(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        try:
            data = forms_print.parse_receipt(form)
        except forms_print.FormInputError as exc:
            return page(request, admin, "forms_receipt.html", values=keep(form, RECEIPT_FIELDS), error=str(exc))
        return single_sheet_page(request, forms_print.receipt_single_sheet(data), back="/forms/receipt")

    return router

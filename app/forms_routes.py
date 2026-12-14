# ruff: noqa: B008
"""HR form screens: clearance (item 9ب) and work-start receipt (9أ).

system_admin only, real CSRF. Clearance: with ?employee_id=N the dues fields are prefilled from recorded
sources (app/clearance_prefill.py). The fields stay editable (HR reviews). Salary is paid by payroll, not
here. The connected screen records nothing: print and Word are refused while a debt is open and has no repayment plan,
or when debt cannot be confirmed (Mo, 30 Nov 10:36 and 10:50 as relayed by the lead). A plan is not a payment.
The typed screen without employee_id stays open but does not print: without a linked employee nothing can be checked against the dues or the debt, so print and Word are refused there too (F-O2). Nothing posts to payroll, leave or any ledger.
The print page has the Arabic sheet on the front and the Chinese sheet on the back.
"""
import logging
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy.orm import Session

from app.ar_translit import latin_name
from app.leave_expiry_balance import expiry_aware_balance, review_count
from app.open_month import today_cairo
from app.payroll_math import money as _money
from app.print_amounts import fmt_pounds, printed_pounds
from app import (article_125, clearance_prefill, debt_repayment_plan, employee_debts, forms_clearance,
                 forms_print, forms_requests)
from app.csrf import csrf_protect, get_csrf_token
from app.db import get_db
from app.dependencies import require_staff_write
from app.form_engine import TemplateFillError
from app.models import AdminAccount, AuditLog, Employee

# Without a linked employee the gate cannot verify dues or debt at all, so the sheet is not printed (F-O2, Instinct
# 9 Dec 2026). It used to print with a warning in the toolbar; a signed clearance sheet carries figures nobody
# checked, and the paper does not show that it was unchecked. This replaces the warn-only branch of Decision 3 for
# this case only: a typed amount that differs from the computed dues is still a warning, never a refusal.
logger = logging.getLogger(__name__)

# Every refused document leaves one line naming the employee, the reason and the route. A refusal that only reaches the
# page reads in the server log as a plain 200, so a sheet that never printed cannot be told from one that did
# (10 Dec 2026).
REFUSAL_REASON_DEBT_OPEN = "debt_open_no_plan"
REFUSAL_REASON_NEGATIVE_DUES = "negative_dues"


def refusal_line(where, employee_id, reason, message):
    logger.warning("form refused route=%s employee=%s reason=%s message=%s",
                   where, employee_id, reason, message)

NO_EMPLOYEE_REFUSED = ("لا يمكن طباعة ورقة إخلاء الطرف بدون موظف مرتبط: لا يمكن التحقق من المستحقات والدين. "
                       "اختر الموظف أولا ثم أعد الطباعة.")

# The approved sentence the screen already carries for a typed amount that differs from the computed dues. Item 11
# reuses it on the server, so nothing new is written.
DIFFERENCE_WARNING = "تنبيه: المبلغ المكتوب يختلف عن صافي المستحقات المحسوب. راجعه قبل الطباعة."

# Mo's clearance decision, approved on 7 Dec 2026: before a sheet prints with a typed amount that
# differs from the computed dues, the clerk sees the amount written, the computed dues and the difference, in that
# order, and confirms the print. The sentence is one line plus the three figures, and each language prints its own.
CLEARANCE_WARNING = {
    "ar": "تنبيه: المبلغ المكتوب {written} ج.م، والمستحق المحسوب {computed} ج.م، والفرق {difference} ج.م. راجعه قبل الطباعة.",
    "en": "Warning: the amount written is {written} EGP, the computed dues are {computed} EGP, and the difference is {difference} EGP. Review it before printing.",
    "zh": "提示：填写金额为 {written} 埃及镑，应结算金额为 {computed} 埃及镑，差额为 {difference} 埃及镑。打印前请核对。",
}
# The negative-dues block reuses the sentence the screen already prints for this state: no new wording.
NEGATIVE_DUES_REFUSED = "المخالصة مفتوحة: السلفة أكبر من المستحقات ويوجد دين على الموظف. لم يُملأ المبلغ المستلم."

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
                # the refusal it can show in the toolbar is translated here (item Y).
                # The sentence names the cause and the fix: the generic "the operation could not be completed" told the
                # clerk nothing about a sheet that was refused for length.
                "refusal_label": translate_text(
                    "الورقة أطول من صفحة واحدة، فلم تُطبع. قصّر النصوص ثم أعد المحاولة.", language),
                # The toolbar is screen text in the page language inside a page pinned to RTL for the sheet's sake, so
                # it carries its own direction. Without it an English sentence printed ".The operation could not be
                # completed" and a Chinese one printed its full stop first.
                "toolbar_dir": "rtl" if language == "ar" else "ltr"}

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

    def expiry_notice(review):
        """What the sheet says about the balance, in the hotel owner's words.

        Three different states, three different sentences: the pass is still running (no number at
        all), the pass failed (a real error), or the pass succeeded and some grants need HR. The old code turned every
        failure into a review item, so "تعذر تشغيل" could never appear.
        """
        if review.get("preparing"):
            return "جارٍ تجهيز الأرصدة، أعد تحميل الصفحة."
        count = review_count(review)
        if count:
            return ("فيه %d منحة منتهية محتاجة مراجعة HR. الرصيد المكتوب فوق ممكن يكون أعلى من الحقيقي "
                    "لحد ما المراجعة تخلص." % count)
        if review.get("pass_failed"):
            return ("تعذر تشغيل مراجعة المنح المنتهية. الرصيد المكتوب فوق ممكن يكون أعلى من الحقيقي — "
                    "راجع مع HR قبل الاعتماد.")
        return ""

    def request_form_response(request, form, notice=""):
        """One sheet, one field set: Arabic with Chinese beneath in those two UIs, English only in the English UI
        (Mo, 5 Dec 2026, 18:36)."""
        language = getattr(request.state, "language", "ar")
        response = templates.TemplateResponse(request=request, name="forms_request_print.html",
                                              context=dict(form=form, back="/forms", english=language == "en",
                                                           notice=notice, **_page_labels(request)))
        response.headers["Cache-Control"] = "no-store"
        return response

    def single_sheet_page(request, sheet, back, warning=None):
        """One sheet with both languages, every statement once (Mo, 28 Nov 2026; 5 Dec 2026 18:34)."""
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

    def shortfall_of(result):
        """The money the gate acts on: the exact dues, not the whole-pound figure the sheet prints.

        A shortfall smaller than a pound survives the rounding, so a final clearance is never printed for someone who
        still owes it (the one-cent block in tests/test_forms_screens.py).
        """
        money = result.exact_net if result.exact_net is not None else result.net
        return None if money is None else money.debt_owed_by_employee

    def debt_open(result):
        """The gate is entered only on a computed shortfall (Mo, 30 Nov 12:31: a positive net with an open debt prints).
        Unknown net is not a shortfall here; the separate 'cannot confirm' check refuses it."""
        shortfall = shortfall_of(result)
        return shortfall is not None and shortfall > 0

    def plan_ok(db, employee_id, result):
        return debt_repayment_plan.plans_cover(db, employee_id, shortfall_of(result))

    def debts_view(db, employee_id):
        return [dict(id=d.id, amount=str(employee_debts.remaining(db, d)), plan=d.repayment_plan, note=d.repayment_note or "", by=d.repayment_plan_by,
                     at=d.repayment_plan_at.date().isoformat() if d.repayment_plan_at else "")
                for d in debt_repayment_plan.open_debts(db, employee_id)]

    def article_125_for(db, employee_id):
        """(year, warning) for the leave year this clearance settles.

        The settled year is the one the service ended in, so a sheet printed in January for someone who left in
        December never reads January's empty year and warns falsely (reviewer 3, 8 Dec 2026).
        """
        today = today_cairo()
        year = article_125.settled_year(clearance_prefill.last_service_end(db, employee_id), today=today)
        return year, article_125.warning_for(db, employee_id, year, on=today)

    def record_article_125(db, admin, employee_id, where):
        """The audit line for a warning the issued sheet carried; a warning nobody logs is a silent decision."""
        if employee_id is None:
            return
        year, shown = article_125_for(db, employee_id)
        if shown is None or not shown.warn:
            return
        article_125.audit(db, actor=admin.username, employee_id=employee_id, year=year, warning=shown, where=where)
        db.commit()

    def clearance_view(request, admin, db, employee_id, values=None, error=None, warning=None, print_refused=False):
        values = dict(values) if values else dict(reason="resignation")
        employee = db.get(Employee, employee_id) if employee_id is not None else None
        connected = None
        if employee is not None:
            fresh = clearance_prefill.check_leave_fresh(db, employee.id, identity_of(request, admin))
            result = clearance_prefill.prefill(db, employee.id, leave_fresh=fresh)
            if not values.get("employee_name"):
                values.update(employee_name=employee.full_name, job_title=employee.position or "",
                              national_id=employee.national_id or "",
                              # The two fields the clerk never types are clipped where they come from: a long Latin
                              # name or Chinese title in the employee file must not refuse a clearance the clerk
                              # cannot fix.
                              employee_name_latin=latin_name(employee)[:120],
                              # An empty Chinese title fills with the English one, so the Chinese panel always says
                              # what the person does; it never falls back to the Arabic title, which would put Arabic
                              # letters in front of a Chinese reader (Mo, 7 Dec 2026; Instinct, item Z2).
                              # Job titles are English in every language (Mo, 1 Dec 12:55/12:59), so the Chinese panel
                              # prints the stored English title instead of an empty Chinese field. position_zh stays
                              # stored; it is simply not what a printed sheet shows.
                              job_title_zh=(employee.position_en or employee.position or "")[:70])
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
                             # The figure on the screen is the printed one: whole pounds, the same figure the
                             # three-figure warning shows, so a clerk never compares 1451.61 with 1,452.
                             calculated_net=None if result.net is None else fmt_pounds(result.net.net),
                             # Article 125 is a warning here, never a refusal. It is judged on the
                             # leave year being settled, not on the year the sheet is printed in.
                             article_125=article_125_for(db, employee.id)[1])
        elif employee_id is not None:
            error = clearance_prefill.reason_ar("employee_not_found")
        return page(request, admin, "forms_clearance.html", values=values, error=error, warning=warning,
                    connected=connected, print_refused=print_refused)

    def gate(db, form, ident, language="ar", where=""):
        """For the connected screen: refuse while a debt is open or the debt cannot be confirmed.

        Returns (error, warning). A form with no employee is refused, not printed (F-O2): nothing can be checked
        against the dues or the debt, and a printed clearance sheet carries figures nobody verified. A typed amount
        that differs from the computed dues stays warn-only.

        A refusal the prefill can name is shown with its own sentence, the same one the connected screen shows: the
        clerk was told "the dues could not be confirmed" and went looking at the amounts while the actual cause was a
        leave decision that was never saved (10 Dec 2026). Each refusal also leaves a log line.
        """
        raw = form.get("employee_id")
        if raw is None or str(raw) == "":
            refusal_line(where, None, "no_employee", NO_EMPLOYEE_REFUSED)
            return NO_EMPLOYEE_REFUSED, None
        employee_id = employee_id_of(form)
        if employee_id is None:
            refusal_line(where, None, "employee_invalid", "الموظف غير صالح.")
            return "الموظف غير صالح.", None
        employee = db.get(Employee, employee_id)
        end = clearance_prefill.last_service_end(db, employee_id) if employee else None
        if employee is None or end is None:
            message = clearance_prefill.reason_ar("last_work_day_not_recorded")
            refusal_line(where, employee_id, "last_work_day_not_recorded", message)
            return message, None
        result = clearance_prefill.prefill(db, employee_id,
                                           leave_fresh=clearance_prefill.check_leave_fresh(db, employee_id, ident))
        if debt_open(result) and not plan_ok(db, employee_id, result):
            message = ("المخالصة مفتوحة: على الموظف دين. لا تُطبع ورقة إخلاء الطرف النهائية حتى تحديد طريقة السداد.")
            refusal_line(where, employee_id, REFUSAL_REASON_DEBT_OPEN, message)
            return message, None
        if result.status != "complete":
            message = clearance_prefill.reason_ar(result.reason)
            refusal_line(where, employee_id, result.reason, message)
            return message, None
        computed = None if result.net is None else Decimal(str(result.net.net))
        if computed is not None and computed < 0:
            # Mo's decision, 7 Dec 2026: when the computed dues are negative the sheet cannot be printed
            # at all. The clerk cannot type a negative received amount, so any printed sheet here carries an invented
            # figure, and a warning is not enough for that.
            refusal_line(where, employee_id, REFUSAL_REASON_NEGATIVE_DUES, NEGATIVE_DUES_REFUSED)
            return NEGATIVE_DUES_REFUSED, None
        return None, amount_warning(form, result, language)

    def amount_warning(form, result, language="ar"):
        """Warn, never block, when the typed amount differs from the computed dues (batch 50 item 11).

        A computed net below zero reaches the same sentence: the clerk cannot type a negative received amount, so the
        sheet is signed on an invented figure unless the difference is put in front of them. The clerk proceeds knowingly.
        """
        detail = difference_detail(form, result)
        if detail is None:
            return None
        sentence = CLEARANCE_WARNING.get(language, CLEARANCE_WARNING["ar"])
        return sentence.format(written=fmt_pounds(detail["written"]), computed=fmt_pounds(detail["computed"]),
                               difference=fmt_pounds(detail["difference"]))

    def difference_detail(form, result):
        """(written, computed, difference) in whole pounds when the typed amount differs from the computed dues."""
        computed = None if result.net is None else _money(Decimal(str(result.net.net)))
        if computed is None:
            return None
        typed = str(form.get("amount_received", "")).strip()
        try:
            typed_amount = _money(Decimal(typed)) if typed else None
        except (InvalidOperation, ValueError):
            return None
        if typed_amount is None:
            return None
        written = printed_pounds(typed_amount)
        computed_printed = printed_pounds(computed)
        if written == computed_printed and typed_amount == computed:
            return None
        return {"written": written, "computed": computed_printed, "difference": written - computed_printed}

    def connected_form(db, form, ident, language="ar", where=""):
        """(blocked message, warning, difference detail, form dict). The paper prints what was posted."""
        error, warning = gate(db, form, ident, language, where)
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
        # The balance on the sheet is read after the expiry engine has run for this employee, so an expired grant
        # is not shown as spendable, and a grant it cannot prove is named instead of quietly lowering the number
        # (item 15, 9 Dec 2026).
        before, review = None, dict(needs_review=[], pass_failed=None)
        if leave_type.tracks_balance:
            view = expiry_aware_balance(db, employee_id=employee.id, leave_type_id=leave_type.id)
            before, review = view["balance"], view
        values = forms_requests.leave_values(employee, record, leave_type, before, today,
                                             getattr(request.state, "language", "ar"))
        return request_form_response(request, forms_requests.leave_form(values, types, selected=leave_type.name_ar),
                                     notice=expiry_notice(review))

    @router.get("/forms/receipt")
    def receipt_form(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        return page(request, admin, "forms_receipt.html")

    def clearance_confirmed(db, form, admin, language, ident, where=""):
        """(blocked, warning, form, detail) with the difference detail, and the confirmation rule applied.

        Mo's decision, 7 Dec 2026: a sheet whose written amount differs from the computed dues prints
        only after the clerk confirms, and the difference is recorded in the audit with the confirming user's name.
        The first submit shows the three figures on the page; the page then carries the confirmation, so the second
        submit prints. Nothing is recorded until the sheet is actually printed: the line itself is written by
        record_clearance_difference once the sheet rendered, so a render that fails leaves no row claiming a print
        (reviewer, 9 Dec 2026).
        """
        blocked, warning, form = connected_form(db, form, ident, language, where)
        detail = None if blocked else difference_detail_of(db, form, ident)
        if warning and detail is not None:
            if str(form.get("confirm_amount", "")).strip() != "1":
                return blocked, warning, form, None
        else:
            detail = None
        return blocked, warning, form, detail

    def record_clearance_difference(db, admin, form, detail):
        """The audit line for a written amount the clerk confirmed, written only after the sheet rendered."""
        if detail is None:
            return
        written, computed, difference = detail["written"], detail["computed"], detail["difference"]
        db.add(AuditLog(actor=admin.username, action="clearance_printed_with_difference",
                        entity_type="employee", entity_id=str(employee_id_of(form) or ""),
                        old_value=f"computed={fmt_pounds(computed)}",
                        new_value=f"written={fmt_pounds(written)}; difference={fmt_pounds(difference)}",
                        reason="printed after explicit confirmation of a written amount that differs from the computed dues"))
        db.commit()

    def difference_detail_of(db, form, ident):
        """The three figures for the posted form, or None when there is no connected employee to compare against."""
        raw = form.get("employee_id")
        if raw is None or str(raw) == "":
            return None
        employee_id = employee_id_of(form)
        if employee_id is None:
            return None
        result = clearance_prefill.prefill(db, employee_id,
                                          leave_fresh=clearance_prefill.check_leave_fresh(db, employee_id, ident))
        return difference_detail(form, result)

    @router.post("/forms/clearance/print", dependencies=[Depends(csrf_protect)])
    async def clearance_print(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        language = getattr(request.state, "language", None) or "ar"
        # The typed values are checked before the dues gate: a form that is already unusable is reported in the clerk's
        # own language, and the gate's sentences are the ones shown for a form that could otherwise have printed.
        try:
            data = forms_print.parse_clearance(form)
        except forms_print.FormInputError as exc:
            refusal_line("/forms/clearance/print", employee_id_of(form), "form_input", str(exc))
            return page(request, admin, "forms_clearance.html", values=keep(form, CLEARANCE_FIELDS), error=str(exc))
        blocked, warning, form, detail = clearance_confirmed(db, form, admin, language, identity_of(request, admin),
                                                            where="/forms/clearance/print")
        if blocked:
            # print_refused: the refusal badge carries the open-debt sentence now, so the banner does not repeat it.
            return clearance_view(request, admin, db, employee_id_of(form), values=keep(form, CLEARANCE_FIELDS),
                                  error=blocked, print_refused=True)
        if warning and str(form.get("confirm_amount", "")).strip() != "1":
            return clearance_view(request, admin, db, employee_id_of(form), values=keep(form, CLEARANCE_FIELDS),
                                  warning=warning)
        # Render first: no "printed" audit row for a sheet that failed to render (reviewer, 9 Dec 2026).
        sheet = single_sheet_page(request, forms_print.clearance_single_sheet(data), back="/forms/clearance",
                                  warning=warning)
        record_clearance_difference(db, admin, form, detail)
        record_article_125(db, admin, employee_id_of(form),
                           "A clearance sheet was printed with the article 125 warning shown.")
        return sheet

    @router.post("/forms/clearance/docx", dependencies=[Depends(csrf_protect)])
    async def clearance_docx(request: Request, db: Session = Depends(get_db), admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        language = getattr(request.state, "language", None) or "ar"
        # The typed values are checked before the dues gate, as on the print route.
        try:
            data = forms_print.parse_clearance(form)
        except forms_print.FormInputError as exc:
            refusal_line("/forms/clearance/docx", employee_id_of(form), "form_input", str(exc))
            return page(request, admin, "forms_clearance.html", values=keep(form, CLEARANCE_FIELDS), error=str(exc))
        blocked, warning, form, detail = clearance_confirmed(db, form, admin, language, identity_of(request, admin),
                                                            where="/forms/clearance/docx")
        if warning and str(form.get("confirm_amount", "")).strip() != "1":
            return clearance_view(request, admin, db, employee_id_of(form), values=keep(form, CLEARANCE_FIELDS),
                                  warning=warning)
        if blocked:
            # print_refused: the refusal badge carries the open-debt sentence now, so the banner does not repeat it.
            return clearance_view(request, admin, db, employee_id_of(form), values=keep(form, CLEARANCE_FIELDS),
                                  error=blocked, print_refused=True)
        # The warning is shown on the clearance page the clerk came from, and the Word file is the same sheet: gating the
        # download behind a second confirmation turned the download into the page again. The warning
        # is kept in the response header so it is not silently lost when the page is not redisplayed.
        warning_headers = {"X-Form-Warning": "1"} if warning else {}
        try:
            # The Word file is built from the same one-sheet clearance data the print page shows, and the template's
            # single-page layout is what keeps it to one page. The one-sheet refusal guards the reportlab FormDoc path
            # only; a SingleSheet is not a FormDoc, so calling it here raised instead of measuring anything.
            body = forms_clearance.render_clearance_docx(data)
        except TemplateFillError as exc:
            return page(request, admin, "forms_clearance.html", values=keep(form, CLEARANCE_FIELDS), error=str(exc))
        # Render first: no "issued" audit row for a Word file that failed to render (reviewer, 9 Dec 2026).
        record_clearance_difference(db, admin, form, detail)
        record_article_125(db, admin, employee_id_of(form),
                           "A clearance sheet was issued as Word with the article 125 warning shown.")
        name = forms_clearance.clearance_filename(data)
        return Response(body, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name),
                                 "Cache-Control": "no-store", **warning_headers})

    @router.post("/forms/receipt/print", dependencies=[Depends(csrf_protect)])
    async def receipt_print(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        try:
            data = forms_print.parse_receipt(form)
        except forms_print.FormInputError as exc:
            return page(request, admin, "forms_receipt.html", values=keep(form, RECEIPT_FIELDS), error=str(exc))
        return single_sheet_page(request, forms_print.receipt_single_sheet(data), back="/forms/receipt")

    return router

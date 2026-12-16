# ruff: noqa: B008
"""سنوات التأمينات: one standalone table page for every employee (owner picked option 1, 30 Nov 2026).

HR types whole years, the date entered and the birth date. HR, finance and the assistant manager write here, the same
roles that open the page (Mo, 3 Dec 2026 22:58:13: whoever can open a screen can save on it), and only on the main laptop. Review first, then save; the service owns the locks, the month and the audit row."""
from app.anniversary import anniversary_in_year
from app.localized_names import employee_name
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_attendance_write, require_leave_read
from app.department_workbook_tiers import counted_insurance_years
from app.insurance_entry_service import (InsuranceEntryRefused, WRITER_ROLES, effective_month_for, record_insurance_entry)
from app.leave_preview_segments import effective_device_role
from app.models import AdminAccount, Employee

FAIL = 'تعذر حفظ سنوات التأمينات. لم يُحفظ أي تغيير. أعد المحاولة.'
BUSY = 'النظام مشغول بعملية أخرى. لم يُحفظ أي تغيير. أعد المحاولة بعد لحظات.'
NEEDS_MAIN = 'أدخل سنوات التأمينات على الجهاز الرئيسي فقط.'
FIELDS = {'csrf_token', 'years', 'entered_on', 'birth_date', 'reason', 'human_confirmed'}


def _today():
    from app.leave_month_earning import CAIRO_TZ
    return datetime.now(CAIRO_TZ).date()


def _years_on(prior, entered_on, day, hold=False):
    return counted_insurance_years(prior=prior, entered_on=entered_on, day=day, hold_before=hold)


def _ten_on(prior, entered_on):
    """The day the counter reaches 10 (a 29 Feb anniversary counts on 28 Feb), None when it cannot be known."""
    if prior is None or entered_on is None:
        return None
    if prior >= 10:
        return 'started'
    k = int(10 - prior)
    return anniversary_in_year(entered_on, entered_on.year + k)


def _thirty_start(employee, today, ten, policy):
    """Decision 5: the 30-day tier starts at the EARLIEST of its three triggers.

    Insurance counter reaching 10, ten completed service years, or age 50. Each trigger counts only when the policy
    uses it, the same flags day_tier reads, so this column cannot promise a tier the engine would not give.
    """
    # Article 124 of law 14/2025 gives a person with a disability 45 days as their own category, so the 30-day column
    # has no start for them: telling them when 30 begins was a promise the engine does not keep (reviewer, 9 Dec 2026).
    if getattr(employee, 'disability_category', False):
        return None
    if ten == 'started':
        return 'started'
    dates = []
    if ten is not None:
        dates.append(ten)
    if employee.hire_date:
        dates.append(anniversary_in_year(employee.hire_date, employee.hire_date.year + 10))
    if policy.tier30_by_age_50 and employee.birth_date:
        dates.append(anniversary_in_year(employee.birth_date, employee.birth_date.year + 50))
    if not dates:
        return None
    earliest = min(dates)
    return 'started' if earliest <= today else earliest


def _view(employee, today, hold=False, language='ar'):
    from app.leave_policy_store import OWNER_DEFAULT_POLICY
    prior, entered = employee.prior_insurance_years, employee.insurance_years_entered_on
    counted = _years_on(prior, entered, today, hold)
    ten = _ten_on(prior, entered)
    if not OWNER_DEFAULT_POLICY.tier30_by_insurance_years and ten is not None:
        ten = None          # the insurance trigger is switched off in the policy
    return dict(id=employee.id, code=employee.code, name=employee_name(employee, language), hire=employee.hire_date,
                years=None if prior is None else int(prior), entered_on=entered, birth=employee.birth_date,
                counted=None if counted is None else int(counted), ten=ten,
                thirty=_thirty_start(employee, today, ten, OWNER_DEFAULT_POLICY))


def _parse(form):
    if set(form) - FIELDS or any(len(form.getlist(k)) != 1 for k in form):
        raise InsuranceEntryRefused(FAIL)
    values = {k: str(form[k]).strip() for k in form if k != 'csrf_token'}
    try:
        years = Decimal(values['years']) if values.get('years') else None
        entered = date.fromisoformat(values['entered_on']) if values.get('entered_on') else None
        birth = date.fromisoformat(values['birth_date']) if values.get('birth_date') else None
    except (InvalidOperation, ValueError) as exc:
        raise InsuranceEntryRefused('أدخل أرقاما وتواريخ صحيحة.') from exc
    return years, entered, birth, values.get('reason', ''), values.get('human_confirmed') == 'yes'


def insurance_years_router(templates):
    router = APIRouter()

    def render(request, admin, *, edit=None, preview=None, saved=None, error=None, status=200):
        secondary = effective_device_role(settings) == 'secondary'
        rows, today = [], _today()
        if not secondary:
            with SessionLocal() as db:
                language = getattr(request.state, 'language', 'ar') or 'ar'
                rows = [_view(e, today, language=language) for e in db.scalars(select(Employee).order_by(Employee.full_name, Employee.id)).all()]
        context = dict(admin=admin.username, csrf_token=get_csrf_token(request), rows=rows, edit=edit, preview=preview,
                       saved=saved, error=error, secondary=secondary, can_write=admin.role in WRITER_ROLES, today=today)
        response = templates.TemplateResponse(request=request, name='insurance_years.html', context=context, status_code=status)
        response.headers['Cache-Control'] = 'no-store'
        return response

    def refuse(exc):
        busy = getattr(getattr(exc, 'orig', None), 'sqlstate', None) == '55P03'
        raise HTTPException(503 if busy else 400, BUSY if busy else FAIL,
                            headers={'Cache-Control': 'no-store', **({'Retry-After': '3'} if busy else {})}) from exc

    def edit_values(employee_id, language='ar'):
        with SessionLocal() as db:
            employee = db.get(Employee, employee_id)
            if employee is None:
                raise HTTPException(404, 'الموظف غير موجود.', headers={'Cache-Control': 'no-store'})
            return _view(employee, _today(), language=language)

    root = '/leave/insurance-years'

    @router.get(root)
    def page(request: Request, admin: AdminAccount = Depends(require_leave_read)):
        return render(request, admin)

    @router.get(root + '/{employee_id}')
    def edit(request: Request, employee_id: int, admin: AdminAccount = Depends(require_attendance_write)):
        if effective_device_role(settings) == 'secondary':
            return render(request, admin, error=NEEDS_MAIN, status=400)
        return render(request, admin, edit=edit_values(employee_id, getattr(request.state, 'language', 'ar') or 'ar'))

    @router.post(root + '/{employee_id}/review', dependencies=[Depends(csrf_protect)])
    async def review(request: Request, employee_id: int, admin: AdminAccount = Depends(require_attendance_write)):
        if request.scope['path'] != f'{root}/{employee_id}/review':
            raise HTTPException(400, 'Canonical operation path required.')
        form = await request.form()
        try:
            if effective_device_role(settings) == 'secondary':
                raise InsuranceEntryRefused(NEEDS_MAIN)
            years, entered, birth, reason, _ = _parse(form)

            def work():
                with SessionLocal() as db:
                    employee = db.get(Employee, employee_id)
                    if employee is None:
                        raise InsuranceEntryRefused('الموظف غير موجود.')
                    month = effective_month_for(db, employee)
                    before = _view(employee, _today(), language=getattr(request.state, 'language', 'ar') or 'ar')
                    today = _today()
                    if (years is None) != (entered is None):
                        raise InsuranceEntryRefused('أدخل عدد السنوات وتاريخ الإدخال معا أو اتركهما فارغين.')
                    if not reason.strip():
                        raise InsuranceEntryRefused('سبب التعديل مطلوب.')
                    if years is not None and (years != years.to_integral_value() or years < 0 or years > 80 or entered > today):
                        raise InsuranceEntryRefused('عدد السنوات رقم صحيح من 0 إلى 80، وتاريخ الإدخال ليس في المستقبل.')
                    if birth is not None and birth > today:
                        raise InsuranceEntryRefused('تاريخ الميلاد غير صحيح.')
                    # The same rule the save path enforces, said here first: a preview that accepts a date the save
                    # then refuses makes HR fill the form twice and tells them nothing about which field is wrong
                    # (review I2, 16 Dec 2026).
                    if entered is not None and birth is not None and entered < birth:
                        raise InsuranceEntryRefused('تاريخ الإدخال لا يسبق تاريخ الميلاد.')
                    counted = _years_on(years, entered, today, True)
                    after = dict(years=None if years is None else int(years), entered_on=entered, birth=birth,
                                 counted=None if counted is None else int(counted), ten=_ten_on(years, entered))
                    return dict(before=before, after=after, month=month, reason=reason.strip())
            preview = await run_in_threadpool(work)
        except InsuranceEntryRefused as exc:
            return render(request, admin, edit=edit_values(employee_id, getattr(request.state, 'language', 'ar') or 'ar'), error=str(exc), status=400)
        except SQLAlchemyError as exc:
            refuse(exc)
        return render(request, admin, edit=edit_values(employee_id, getattr(request.state, 'language', 'ar') or 'ar'),
                      preview=dict(**preview, years='' if years is None else int(years),
                                   entered_on=entered.isoformat() if entered else '', birth=birth.isoformat() if birth else ''))

    @router.post(root + '/{employee_id}/save', dependencies=[Depends(csrf_protect)])
    async def save(request: Request, employee_id: int, admin: AdminAccount = Depends(require_attendance_write)):
        if request.scope['path'] != f'{root}/{employee_id}/save':
            raise HTTPException(400, 'Canonical operation path required.')
        form = await request.form()
        try:
            years, entered, birth, reason, confirmed = _parse(form)
            if not confirmed:
                raise InsuranceEntryRefused('أكّد البيانات كما هي معروضة قبل الحفظ.')

            def work():
                with SessionLocal() as db:
                    db.execute(text("SET LOCAL lock_timeout = '3s'"))
                    month = record_insurance_entry(db, employee_id=employee_id, role=admin.role, actor=admin.username,
                                                   actor_id=admin.id, whole_years=years, entered_on=entered,
                                                   birth_date=birth, reason=reason, settings=settings)
                    db.commit()
                    return month
            month = await run_in_threadpool(work)
        except InsuranceEntryRefused as exc:
            return render(request, admin, edit=edit_values(employee_id, getattr(request.state, 'language', 'ar') or 'ar'), error=str(exc), status=400)
        except SQLAlchemyError as exc:
            refuse(exc)
        return render(request, admin, saved=dict(month=month, employee=edit_values(employee_id, getattr(request.state, 'language', 'ar') or 'ar')))

    return router


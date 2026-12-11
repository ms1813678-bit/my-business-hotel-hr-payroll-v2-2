# ruff: noqa: B008
"""Experience certificate: review the service record, then print. Nothing about the employee is changed.

Rules (Mo, 2 Dec 2026 16:34-16:35, recorded in my-business-hotel-forms-and-scope-additions): issued on request
after six months of service; a rehire's service periods are added together; a leaver's certificate is dated to
the last working day; the HR manager signs and the stamp box sits beside the signature. The paragraph is the
final text in app/experience_certificate_text.py. The printed sheet is Arabic and Chinese on one sheet in every
UI language (Mo, 5 Dec 2026) and keeps its own right-to-left direction whatever the interface language is.
"""
import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from app import experience_certificate as ec
from app.ar_translit import latin_spelling
from app import experience_certificate_text as text
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_staff_write
from app.i18n import translate_text
from app.print_layout import template_logo_url
from app.models import AdminAccount, AuditLog, Employee, EmployeeServicePeriod
from app.open_month import today_cairo
from app.salary_certificate_text import HOTEL_NAME

TITLE = 'شهادة خبرة      工作证明'
LOGO_URL = None  # resolved per request through app.print_layout (batch 50 item 7)
# The HR manager signs and the stamp box sits beside it (Mo, 2 Dec 2026). Labels are the approved ones: the HR manager
# title is app/i18n.py's sig_hr, the signature and stamp labels are the salary certificate's.
SIGNATURES = ('مدير الموارد البشرية / 人力资源经理', 'التوقيع / 签字：________________', 'ختم الفندق / 酒店盖章：________________')


class _Period:
    def __init__(self, start, end):
        self.start_date, self.end_date = start, end


def service_record(db, employee_id: int, as_of: date | None = None) -> dict:
    """The facts the certificate prints, from the service periods (the hire date when none are recorded)."""
    as_of = as_of or today_cairo()
    employee = db.get(Employee, employee_id, populate_existing=True)
    if employee is None:
        raise ValueError('اختر موظفا.')
    rows = db.scalars(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == employee_id)
                      .order_by(EmployeeServicePeriod.start_date)).all()
    periods = [_Period(r.start_date, r.end_date) for r in rows] or [_Period(employee.hire_date, None)]
    verdict = ec.state(employee, periods, as_of)
    leaver = employee.status != 'active'
    if leaver and verdict['last_working_day'] is None:
        raise ValueError('تاريخ آخر يوم عمل غير مسجل لهذا الموظف.')
    start = min(p.start_date for p in periods)
    return dict(employee=employee, periods=periods, eligible=verdict['eligible'], months=verdict['months'],
                days=verdict['days'], start_date=start, end_date=verdict['date'], leaver=leaver)


def sheets(record: dict):
    """The printed certificate is Arabic and Chinese in every UI language (Mo, 5 Dec 2026)."""
    employee = record['employee']
    # A translated field that is empty never blocks the certificate: the title falls back English, then the stored
    # title, then the Chinese one, and the name falls back to the Latin one when the Arabic is missing. The print is
    # refused only when the employee has no name at all, because a certificate that identifies nobody is worse than
    # an error (Mo, 7 Dec 2026).
    title = (employee.position_en or employee.position or getattr(employee, 'position_zh', None) or '').strip()
    name = (employee.full_name or '').strip() or (getattr(employee, 'full_name_latin', None) or '').strip()
    # The Chinese sentence speaks Chinese, so it carries the Latin spelling of the name, generated the same way the
    # salary certificate generates it; the Arabic name went into the Chinese sentence until 11 Dec 2026, which is the
    # one thing a reader of that block cannot read. The Arabic block keeps the name the record holds.
    latin_name = latin_spelling(employee.full_name or '', getattr(employee, 'full_name_latin', None)) or name
    args = dict(job_title=title, start_date=record['start_date'], end_date=record['end_date'])
    return [('ar', [text.paragraph('ar', name=name, **args)]),
            ('zh', [text.paragraph('zh', name=latin_name, **args)])]


def certificate_router(templates):
    router = APIRouter()

    def toolbar_word(request):
        """The print button in the interface language, from the approved string: the sheet itself is one language."""
        return translate_text('طباعة', getattr(request.state, 'language', 'ar'))

    @router.get('/forms/experience-certificate')
    def review(request: Request, employee_id: int | None = None, admin: AdminAccount = Depends(require_staff_write)):
        record, error = None, None
        with SessionLocal() as db:
            employees = db.scalars(select(Employee).order_by(Employee.full_name)).all()
            if employee_id is not None:
                try:
                    record = service_record(db, employee_id)
                    if not record['eligible']:
                        error = 'لا تصدر شهادة الخبرة قبل ست شهور خدمة.'
                except ValueError as exc:
                    error = str(exc)
            response = templates.TemplateResponse(request=request, name='experience_certificate.html', context=dict(
                employees=employees, selected=employee_id, record=record, error=error,
                csrf_token=get_csrf_token(request)))
            response.headers['Cache-Control'] = 'no-store'
            return response

    @router.post('/forms/experience-certificate/issue', dependencies=[Depends(csrf_protect)])
    async def issue(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        if (set(form) - {'csrf_token', 'employee_id', 'confirmed'} or any(len(form.getlist(k)) != 1 for k in form)
                or form.get('confirmed') != 'yes'):
            raise HTTPException(400, 'راجع البيانات وأكد إصدار الشهادة.')
        try:
            employee_id = int(str(form.get('employee_id', '')))
            with SessionLocal.begin() as db:
                record = service_record(db, employee_id)
                if not record['eligible']:
                    raise ValueError('لا تصدر شهادة الخبرة قبل ست شهور خدمة.')
                response = templates.TemplateResponse(request=request, name='experience_certificate_print.html',
                                                      context=dict(sections=sheets(record), title=TITLE,
                                                                   signatures=SIGNATURES, hotel_name=HOTEL_NAME,
                                                                   logo_url=template_logo_url(),
                                                                   print_label=toolbar_word(request)))
                db.add(AuditLog(actor=admin.username, action='experience_certificate_issued', entity_type='employee',
                                entity_id=str(employee_id), old_value=None,
                                new_value=json.dumps(dict(start=record['start_date'].isoformat(),
                                                          end=record['end_date'].isoformat(),
                                                          months=str(record['months'])), sort_keys=True),
                                # The line records the role that issued it; it used to say the HR manager for
                                # every issuer (review of 8 Dec 2026, CERT-3, same as the salary certificate).
                                reason=f'{admin.role} reviewed and confirmed certificate issue.'))
            response.headers['Cache-Control'] = 'no-store'
            return response
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router

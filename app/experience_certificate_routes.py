# ruff: noqa: B008
"""Experience certificate: review the service record, then print. Nothing about the employee is changed.

Rules (Mo, 2 Dec 2026 16:34-16:35, recorded in my-business-hotel-forms-and-scope-additions): issued on request
after six months of service; a rehire's service periods are added together; a leaver's certificate is dated to
the last working day; the HR manager signs and the stamp box sits beside the signature. The paragraph is the
final text in app/experience_certificate_text.py. The printed sheet follows the salary certificate pattern:
Arabic UI prints Arabic and Chinese on one sheet, Chinese UI Chinese, English UI English.
"""
import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from app import experience_certificate as ec
from app import experience_certificate_text as text
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_staff_write
from app.models import AdminAccount, AuditLog, Employee, EmployeeServicePeriod
from app.open_month import today_cairo
from app.salary_certificate_text import HOTEL_NAME, language_of

TITLES = {'ar': 'شهادة خبرة      工作证明', 'zh': '工作证明', 'en': 'Experience Certificate'}
LOGO_URL = '/static/hotel-logo-transparent.png'
# The HR manager signs and the stamp box sits beside it (Mo, 2 Dec 2026). Labels are the approved ones: the HR manager
# title is app/i18n.py's sig_hr, the signature and stamp labels are the salary certificate's.
SIGNATURES = {
    'ar': ('مدير الموارد البشرية / 人力资源经理', 'التوقيع / 签字：________________', 'ختم الفندق / 酒店盖章：________________'),
    'zh': ('人力资源经理', '签字：________________', '酒店盖章：________________'),
    'en': ('HR Manager', 'Signature: ________________', 'Hotel stamp: ________________'),
}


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


def sheets(record: dict, language: str):
    employee = record['employee']
    title = (employee.position_en or employee.position or '').strip()
    args = dict(job_title=title, start_date=record['start_date'], end_date=record['end_date'])
    latin = (employee.full_name_latin or employee.full_name).strip()
    chosen = language_of(language)
    ar = text.paragraph('ar', name=employee.full_name, **args)
    zh = text.paragraph('zh', name=employee.full_name, **args)
    en = text.paragraph('en', name=latin, **args)
    if chosen == 'en':
        return [('en', [en])]
    if chosen == 'zh':
        return [('zh', [zh])]
    return [('ar', [ar]), ('zh', [zh])]


def certificate_router(templates):
    router = APIRouter()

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
                language = language_of(getattr(request.state, 'language', None))
                response = templates.TemplateResponse(request=request, name='experience_certificate_print.html',
                                                      context=dict(sections=sheets(record, language), title=TITLES[language],
                                                                   signatures=SIGNATURES[language], hotel_name=HOTEL_NAME,
                                                                   logo_url=LOGO_URL))
                db.add(AuditLog(actor=admin.username, action='experience_certificate_issued', entity_type='employee',
                                entity_id=str(employee_id), old_value=None,
                                new_value=json.dumps(dict(start=record['start_date'].isoformat(),
                                                          end=record['end_date'].isoformat(),
                                                          months=str(record['months'])), sort_keys=True),
                                reason='HR Manager reviewed and confirmed certificate issue.'))
            response.headers['Cache-Control'] = 'no-store'
            return response
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router

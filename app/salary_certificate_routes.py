# ruff: noqa: B008
"""Salary-certificate review and issue. No salary or employee edits are persisted."""
import json
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.print_layout import template_logo_url
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_staff_write
from app.i18n import translate_text
from app.models import AdminAccount, AuditLog, Employee
from app.overtime_day_award import authority
from app.employee_limits import MAX_BASIC_SALARY
from app.print_amounts import printed_pounds
from app.salary_certificate import certificate_number_check, certificate_source
from app.salary_words import currency_words
from app.salary_certificate_text import (FIELDS, HOTEL_NAME, SIGNATURES, TITLES, blank_sheets, language_of,
                                         parse_amount, sheets, validate, word_document)


def certificate_router(templates):
    router = APIRouter()

    def toolbar_word(request):
        """The print button in the interface language, from the approved string: the page itself is one language."""
        return translate_text('طباعة', getattr(request.state, 'language', 'ar'))

    def identity(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
                    session_version=request.session.get('admin_session_version'),
                    expected_epoch=getattr(request.state, 'restore_epoch', None))

    @router.get('/forms/salary-certificate')
    def review(request: Request, employee_id: int | None = None, admin: AdminAccount = Depends(require_staff_write)):
        source, values, error = None, {}, None
        with SessionLocal() as db:
            employees = db.scalars(select(Employee).where(Employee.status == 'active').order_by(Employee.full_name)).all()
            if employee_id is not None:
                try:
                    source, values = certificate_source(db, employee_id)
                except ValueError as exc:
                    error = str(exc)
            response = templates.TemplateResponse(request=request, name='salary_certificate.html', context=dict(
                employees=employees, selected=employee_id, source=source, values=values, error=error,
                # The field carries the month's own total and the server refuses any other number, so this is a
                # stop for a typo, not a second ceiling: a total made of a legal basic plus allowances may sit above
                # the basic-salary ceiling (CERT-2, Main, 9 Dec 2026).
                max_salary=(int(Decimal(str(values['salary']))) if values and values.get('salary')
                            else int(MAX_BASIC_SALARY)),
                csrf_token=get_csrf_token(request)))
            response.headers['Cache-Control'] = 'no-store'
            return response

    @router.get('/forms/salary-certificate/blank')
    def blank(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        """The salary certificate printed empty, for hand filling. Reads nothing and records nothing."""
        language = language_of(getattr(request.state, 'language', None))
        response = templates.TemplateResponse(request=request, name='salary_certificate_print.html',
                                              context=dict(sections=blank_sheets(language), title=TITLES[language],
                                                           signatures=SIGNATURES[language], hotel_name=HOTEL_NAME,
                                                           logo_url=template_logo_url(),
                                                           print_label=toolbar_word(request)))
        response.headers['Cache-Control'] = 'no-store'
        return response

    @router.post('/forms/salary-certificate/issue', dependencies=[Depends(csrf_protect)])
    async def issue(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        allowed = set(FIELDS) | {'csrf_token', 'employee_id', 'digest', 'confirmed', 'output'}
        if set(form) - allowed or any(len(form.getlist(k)) != 1 for k in form) or form.get('confirmed') != 'yes':
            raise HTTPException(400, 'راجع البيانات وأكد إصدار الشهادة.')
        output = form.get('output', 'print')
        if output not in {'print', 'docx'}:
            raise HTTPException(400)
        try:
            values = validate({k: str(form.get(k, '')) for k in FIELDS})
            employee_id = int(str(form.get('employee_id', '')))
            with SessionLocal.begin() as db:
                actor = authority(db, identity(request, admin))
                if actor.role not in ('system_admin', 'finance'):
                    # The sentence names the roles the guard actually lets through. It used to say the HR manager
                    # alone, which the code never did (review of 8 Dec 2026, CERT-3).
                    raise ValueError("إصدار الشهادة متاح لمدير الموارد البشرية أو المدير المالي فقط.")
                from sqlalchemy import text
                db.execute(text('LOCK TABLE employees, employee_service_periods, payroll_runs, payroll_items, payroll_item_allowances IN SHARE MODE'))
                source, initial = certificate_source(db, employee_id)
                if str(form.get('digest', '')) != source['digest']:
                    raise ValueError('تغير مصدر البيانات. افتح المراجعة من جديد قبل الإصدار.')
                # The sheet prints the number HR typed, and the letters are computed from that same number, never
                # from the source total: a difference is a warning on the review page, not a refusal (decision 2,
                # restored by Main 9 Dec 2026). Typed words still never reach the certificate.
                values['salary'] = certificate_number_check(parse_amount(values['salary']), source)
                words_ar, words_zh = currency_words(printed_pounds(Decimal(values['salary'])))
                values['salary_words_ar'], values['salary_words_zh'] = words_ar, words_zh
                language = language_of(getattr(request.state, 'language', None))
                if output == 'docx':
                    response = Response(word_document(values, language), media_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                                        headers={'Content-Disposition': 'attachment; filename="salary-certificate.docx"'})
                else:
                    response = templates.TemplateResponse(request=request, name='salary_certificate_print.html',
                                                          context=dict(sections=sheets(values, language), title=TITLES[language],
                                                                       signatures=SIGNATURES[language], hotel_name=HOTEL_NAME,
                                                                       logo_url=template_logo_url(),
                                                                       print_label=toolbar_word(request)))
                db.add(AuditLog(actor=actor.username, action='salary_certificate_issued', entity_type='employee',
                    entity_id=str(employee_id), old_value=json.dumps(source, ensure_ascii=True, sort_keys=True),
                    new_value=json.dumps(dict(values=values, output=output), ensure_ascii=True, sort_keys=True),
                    reason=f'{actor.role} reviewed and confirmed certificate issue.'))
            response.headers['Cache-Control'] = 'no-store'
            return response
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except SQLAlchemyError as exc:
            raise HTTPException(409, 'تعذر إصدار الشهادة. لم يُسجّل أي إصدار. أعد فتح المراجعة.') from exc

    return router

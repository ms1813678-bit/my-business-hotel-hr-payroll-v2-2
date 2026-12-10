# ruff: noqa: B008
"""Read-only termination evidence display: no deduction, settlement or carry posting."""
import json
import re
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from app.db import SessionLocal
from app.open_month import today_cairo
from app.dependencies import require_staff_write
from app.leave_termination_evidence import read_termination_evidence, service_days_since_hire
from app.models import AdminAccount, Employee, LeaveMonthEarning, LeaveOpeningSelection
from app.restore_lock import takes_exclusive_credential_gate
from decimal import Decimal


ISSUE_ALERTS = {
    'register_evidence_after_final_service_end_requires_review': 'سجل بعد نهاية الخدمة يحتاج مراجعة',
    'multiple_service_periods_rehire_scope_unresolved': 'فترات خدمة متعددة (إعادة تعيين) — نطاق احتساب الاستخدام غير محسوم (س2)',
    'six_month_boundary_incomplete_dates': 'حد الستة أشهر غير مكتمل — تاريخ التعيين أو نهاية العمل غير متاح',
    'annual_use_history_incomplete_not_zero': 'أيام غير معروفة في السجل — الاستخدام غير مكتمل وليس صفرا',
    'original_hire_and_first_service_start_disagree': 'تاريخ التعيين الأصلي وبداية أول فترة خدمة غير متطابقين',
    'linked_legacy_leave_evidence_unresolved_no_register_inference': 'أدلة إجازات مرتبطة غير محسومة — لا استنتاج من السجل',
}


# A refusal names the person, the day and the next step, in the hotel's language. The engine's own sentence is
# kept underneath as the detail, so nothing is hidden and a reviewer can still find it (Main, 9 Dec 2026).
OUTSIDE_SERVICE = re.compile(r'employee (\d+), day (\d{4}-\d{2}-\d{2})')


# The sentence is authored in Arabic and localized at the moment it is shown: an English or Chinese page printed an
# Arabic refusal under an English page (Main, 10 Dec 2026). The engine's own words stay as the detail underneath.
OUTSIDE_SERVICE_SENTENCE = ('الموظف رقم %s: فيه كود حضور على %s بعد نهاية الخدمة أو في يوم مش داخل الخدمة. '
                            'شيل الكود من اليوم ده أو صحّح فترة الخدمة، وبعدها اعرض الإثبات تاني.')
NO_MONTHLY_EARNING_SENTENCE = ('مفيش استحقاق شهري محفوظ للموظف %s على المصدر المختار، فمش ممكن نعرض أدلة الإنهاء. '
                               'احسب الاستحقاق الشهري للموظف على المصدر ده، وبعدها اعرض الإثبات تاني.')
UNREADABLE_EVIDENCE_SENTENCE = ('تعذر عرض أدلة الإنهاء للموظف %s: بيانات الإثبات ناقصة أو غير مقروءة. '
                                'راجع تاريخ نهاية العمل وفترة الخدمة والسجل، وبعدها اعرض تاني.')


def refusal_text(exc, employee, language='ar'):
    """(hotel-facing sentence in the page's language, engine detail) for a refusal that is not a date mismatch."""
    from app.i18n import translate_text
    detail = str(exc).strip()
    outside = OUTSIDE_SERVICE.search(detail)
    if outside:
        number, day = outside.groups()
        return (translate_text(OUTSIDE_SERVICE_SENTENCE, language) % (number, day), detail)
    if not detail:
        return '', ''
    name = getattr(employee, 'code', None) or getattr(employee, 'id', None) or ''
    if 'Recorded monthly earning evidence required' in detail:
        # The real reason: there is no saved monthly earning to read, so nothing about the date is wrong.
        return (translate_text(NO_MONTHLY_EARNING_SENTENCE, language) % name, detail)
    return (translate_text(UNREADABLE_EVIDENCE_SENTENCE, language) % name, detail)


def termination_router(templates):
    router = APIRouter()

    def identity(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
            session_version=request.session.get('admin_session_version'),
            expected_epoch=request.state.restore_epoch)

    def render(request, actor, **values):
        context = dict(admin=actor, selection_id='', employee=None, evidence=None,
            end_work_date='', mismatch=False, unavailable=False, refusal='', refusal_detail='',
            hire_date='', service_days=0, annual_taken=None, unknown_days=0, alerts=())
        context.update(values)
        response = templates.TemplateResponse(request=request,
            name='leave_termination.html', context=context)
        response.headers['Cache-Control'] = 'no-store'
        return response

    root = '/leave/termination-evidence/{selection_id}'
    @router.get(root)
    @takes_exclusive_credential_gate
    def page(request: Request, selection_id: str, end_work_date: str | None = None,
             admin: AdminAccount = Depends(require_staff_write)):
        try:
            if re.fullmatch('[0-9a-f]{64}', selection_id) is None:
                raise ValueError('Canonical source selection required.')
            submitted = end_work_date is not None
            end = None
            if submitted:
                if re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}', end_work_date) is None:
                    raise ValueError('Explicit recorded final work date required.')
                end = date.fromisoformat(end_work_date)
            with SessionLocal() as db, db.no_autoflush:
                opening = db.get(LeaveOpeningSelection, selection_id, populate_existing=True)
                if opening is None:
                    raise ValueError('Confirmed source selection required.')
                employee = db.get(Employee, opening.employee_id, populate_existing=True)
                if not submitted:
                    return render(request, admin.username, selection_id=selection_id,
                        employee=employee)
                # The reading of the saved evidence sits inside the same handler as the evidence read itself. A
                # refusal raised before it (no recorded monthly earning, an unreadable saved source) used to escape to
                # the outer 400, so the page answered "check the source and date" while this page has a place to show
                # the real reason and a place to show "unavailable" (Main, 10 Dec 2026).
                try:
                    monthly = db.scalars(select(LeaveMonthEarning).where(
                        LeaveMonthEarning.employee_id == employee.id,
                        LeaveMonthEarning.selection_id == selection_id,
                        ).order_by(LeaveMonthEarning.month_start.desc()).limit(1)).first()
                    if monthly is None:
                        raise ValueError('Recorded monthly earning evidence required.')
                    saved = json.loads(monthly.source_json)
                    insurance = {(i, date.fromisoformat(m)): Decimal(v) if v is not None else None
                        for i, m, v in saved['current_insurance_years']}
                    age_dates = {date.fromisoformat(m): date.fromisoformat(d)
                        for m, d in saved['age_evaluation_dates']}
                    # The six-month classification is computed inside the evidence
                    # read from the recorded hire date and this service end; the
                    # screen never supplies or overrides it (writer default).
                    evidence = read_termination_evidence(db, selection_id=selection_id,
                        department_id=employee.department_id, end_work_date=end,
                        current_insurance_years=insurance, age_evaluation_dates=age_dates,
                        release_evaluated_on=today_cairo(),
                        **identity(request, admin))
                except ValueError as exc:
                    # Decision 17: only a real date disagreement is a mismatch. Every other refusal is shown
                    # with its own reason: "the evidence is unavailable, and it is not a date difference" told
                    # HR nothing about which day to fix or what to do (Main, 9 Dec 2026).
                    if 'matching final recorded service end' in str(exc):
                        return render(request, admin.username, selection_id=selection_id,
                            employee=employee, end_work_date=end.isoformat(), mismatch=True)
                    reason, detail = refusal_text(exc, employee, getattr(request.state, 'language', 'ar'))
                    if reason:
                        return render(request, admin.username, selection_id=selection_id,
                            employee=employee, end_work_date=end.isoformat(), refusal=reason,
                            refusal_detail=detail)
                    return render(request, admin.username, selection_id=selection_id,
                        employee=employee, end_work_date=end.isoformat(), unavailable=True)
                alerts = [ISSUE_ALERTS[i] for i in evidence.issues if i in ISSUE_ALERTS]
                if evidence.negative_scenario_categories:
                    alerts.append('أرصدة سيناريو سالبة تحتاج مراجعة')
                return render(request, admin.username, selection_id=selection_id,
                    employee=employee, evidence=evidence, end_work_date=end.isoformat(),
                    hire_date=employee.hire_date.isoformat() if type(employee.hire_date) is date else '',
                    service_days=service_days_since_hire(employee.hire_date, end),
                    annual_taken=evidence.annual_taken_since_hire,
                    unknown_days=evidence.unknown_service_days_since_hire, alerts=alerts)
        except (ValueError, TypeError, SQLAlchemyError) as exc:
            raise HTTPException(400,
                'تعذر عرض أدلة إنهاء الخدمة. راجع المصدر والتاريخ المحدد.') from exc
    from app.leave_termination_decision_routes import termination_decision_router
    router.include_router(termination_decision_router(templates))
    return router

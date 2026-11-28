# ruff: noqa: B008
"""Read-only termination evidence display: no deduction, settlement or carry posting."""
import json
import re
from datetime import date, timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from app.db import SessionLocal
from app.dependencies import require_system_admin
from app.leave_termination_evidence import read_termination_evidence
from app.models import AdminAccount, Employee, LeaveMonthEarning, LeaveOpeningSelection
from decimal import Decimal


ISSUE_ALERTS = {
    'register_evidence_after_final_service_end_requires_review': 'سجل بعد نهاية الخدمة يحتاج مراجعة',
    'multiple_service_periods_rehire_scope_unresolved': 'فترات خدمة متعددة (إعادة تعيين) — نطاق احتساب الاستخدام غير محسوم (س2)',
    'six_month_boundary_not_selected': 'حد الستة أشهر لم يحدد يدويا بعد',
    'annual_use_history_incomplete_not_zero': 'أيام غير معروفة في السجل — الاستخدام غير مكتمل وليس صفرا',
    'original_hire_and_first_service_start_disagree': 'تاريخ التعيين الأصلي وبداية أول فترة خدمة غير متطابقين',
    'linked_legacy_leave_evidence_unresolved_no_register_inference': 'أدلة إجازات مرتبطة غير محسومة — لا استنتاج من السجل',
}


def termination_router(templates):
    router = APIRouter()

    def identity(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
            session_version=request.session.get('admin_session_version'),
            expected_epoch=request.state.restore_epoch)

    def render(request, actor, **values):
        context = dict(admin=actor, selection_id='', employee=None, evidence=None,
            end_work_date='', under_six=None, mismatch=False, hire_date='',
            service_days=0, annual_taken=None, unknown_days=0, alerts=())
        context.update(values)
        response = templates.TemplateResponse(request=request,
            name='leave_termination.html', context=context)
        response.headers['Cache-Control'] = 'no-store'
        return response

    root = '/leave/termination-evidence/{selection_id}'
    @router.get(root)
    def page(request: Request, selection_id: str, end_work_date: str | None = None,
             under_six: str | None = None,
             admin: AdminAccount = Depends(require_system_admin)):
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
                # D1 undecided: the six-month boundary is never computed by the
                # screen. The documented manual checkbox maps to the first day no
                # longer under six months (checked) or the final day itself.
                if under_six == 'on':
                    boundary = end + timedelta(days=1)
                elif under_six == 'off':
                    boundary = end
                else:
                    boundary = None
                try:
                    evidence = read_termination_evidence(db, selection_id=selection_id,
                        department_id=employee.department_id, end_work_date=end,
                        current_insurance_years=insurance, age_evaluation_dates=age_dates,
                        release_evaluated_on=date.today(), six_month_boundary=boundary,
                        **identity(request, admin))
                except ValueError:
                    return render(request, admin.username, selection_id=selection_id,
                        employee=employee, end_work_date=end.isoformat(),
                        under_six=(under_six if under_six in ('on', 'off') else None),
                        mismatch=True)
                alerts = [ISSUE_ALERTS[i] for i in evidence.issues if i in ISSUE_ALERTS]
                if evidence.negative_scenario_categories:
                    alerts.append('أرصدة سيناريو سالبة تحتاج مراجعة')
                return render(request, admin.username, selection_id=selection_id,
                    employee=employee, evidence=evidence, end_work_date=end.isoformat(),
                    under_six=(under_six if under_six in ('on', 'off') else None),
                    hire_date=employee.hire_date.isoformat(),
                    service_days=(end - employee.hire_date).days,
                    annual_taken=evidence.annual_taken_since_hire,
                    unknown_days=evidence.unknown_service_days_since_hire, alerts=alerts)
        except (ValueError, TypeError, SQLAlchemyError) as exc:
            raise HTTPException(400,
                'تعذر عرض أدلة إنهاء الخدمة. راجع المصدر والتاريخ المحدد.') from exc
    return router

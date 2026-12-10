# ruff: noqa: B008
"""Advance policy screen: HR Manager and finance, explicit reason, audit beside form."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.advance_policy import change_policy, current_policy
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_payroll_access
from app.models import AdminAccount, AdvancePolicyChange, Department
from app.overtime_divisor import nine_hour_department_ids, save_departments, saved_department_ids
from app.restore_lock import takes_exclusive_credential_gate


def advance_policy_router(templates):
    router = APIRouter()

    @router.get('/settings/advance-policy')
    def page(request: Request, admin: AdminAccount = Depends(require_payroll_access)):
        with SessionLocal() as db:
            ordinary, exceptional, policy_id = current_policy(db)
            history = db.scalars(select(AdvancePolicyChange).order_by(AdvancePolicyChange.id.desc()).limit(100)).all()
            departments = db.scalars(select(Department).order_by(Department.name)).all()
            nine_hour_ids = nine_hour_department_ids(db)
            response = templates.TemplateResponse(request=request, name='advance_policy.html', context=dict(
                ordinary=ordinary, exceptional=exceptional, policy_id=policy_id, history=history,
                departments=departments, nine_hour_ids=nine_hour_ids,
                nine_hour_auto=saved_department_ids(db) is None,
                csrf_token=get_csrf_token(request), error=request.query_params.get('error'),
                depts_error=request.query_params.get('error') == 'depts',
                saved=request.query_params.get('saved'),
                depts_saved=request.query_params.get('saved') == 'depts'))
            response.headers['Cache-Control'] = 'no-store'
            return response

    @router.post('/settings/advance-policy', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def save(request: Request, admin: AdminAccount = Depends(require_payroll_access)):
        form = await request.form()
        allowed = {'csrf_token', 'ordinary', 'exceptional', 'reason', 'expected_id'}
        if set(form) != allowed or any(len(form.getlist(k)) != 1 for k in form):
            raise HTTPException(400, 'راجع بيانات نسب السلف.')
        try:
            expected_id = int(str(form['expected_id'])) if form['expected_id'] else None
            with SessionLocal.begin() as db:
                change_policy(db, ordinary=str(form['ordinary']), exceptional=str(form['exceptional']),
                    reason=str(form['reason']), expected_id=expected_id,
                    identity=dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
                        session_version=request.session.get('admin_session_version'),
                        expected_epoch=getattr(request.state, 'restore_epoch', None)))
        except (ValueError, SQLAlchemyError):
            return RedirectResponse('/settings/advance-policy?error=save', status_code=303)
        return RedirectResponse('/settings/advance-policy?saved=1', status_code=303)

    @router.post('/settings/overtime-divisor', dependencies=[Depends(csrf_protect)])
    async def save_overtime_divisor(request: Request, admin: AdminAccount = Depends(require_payroll_access)):
        form = await request.form()
        allowed = {'csrf_token', 'reason', 'department_ids'}
        if set(form) - allowed or len(form.getlist('reason')) != 1:
            raise HTTPException(400, 'راجع أقسام ٩ ساعات.')
        try:
            with SessionLocal.begin() as db:
                save_departments(db, department_ids=[int(value) for value in form.getlist('department_ids')],
                    reason=str(form['reason']), actor=admin.username)
        except (ValueError, SQLAlchemyError):
            return RedirectResponse('/settings/advance-policy?error=depts', status_code=303)
        return RedirectResponse('/settings/advance-policy?saved=depts', status_code=303)

    return router

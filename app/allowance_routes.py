# ruff: noqa: B008
"""Allowance entry for system admin, payroll-sheet reads retain payroll roles."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import SQLAlchemyError

from app.allowance_catalog import KINDS, total, label
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_staff_write
from app.models import AdminAccount, PayrollItem, PayrollRun
from app.payroll_allowances import save_allowances
from app.restore_lock import takes_exclusive_credential_gate


def allowance_router(templates):
    router = APIRouter()

    @router.get('/payroll/items/{item_id}/allowances')
    def entry(item_id: int, request: Request, admin: AdminAccount = Depends(require_staff_write)):
        with SessionLocal() as db:
            item = db.get(PayrollItem, item_id)
            if item is None:
                raise HTTPException(404)
            run = db.get(PayrollRun, item.payroll_run_id)
            # A closed, approved or paid item cannot take allowances, so the page does not open for one (Main, 8 Dec
            # 2026): opening it invited an edit that the save path then refused.
            from app.overtime_day_award import item_has_payment
            if run is None or run.status not in {'draft', 'reopened'} or item_has_payment(db, item.id):
                raise HTTPException(409, 'لا يمكن تعديل بدلات مسير معتمد أو مقفول أو له دفعة مسجلة.')
            amounts = {row.kind: str(row.amount) for row in item.allowances}
            note = next((row.note for row in item.allowances if row.kind == 'other'), '')
            response = templates.TemplateResponse(request=request, name='payroll_allowances.html', context=dict(
                item=item, run=run, catalog=[(k, label(k, request.state.language)) for k in KINDS], amounts=amounts, other_note=note, allowance_total=total(item),
                csrf_token=get_csrf_token(request), error=request.query_params.get('error')))
            response.headers['Cache-Control'] = 'no-store'
            return response

    @router.post('/payroll/items/{item_id}/allowances', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def save(item_id: int, request: Request, admin: AdminAccount = Depends(require_staff_write)):
        form = await request.form()
        allowed = {'csrf_token', 'other_note'} | set(KINDS)
        if set(form) - allowed or any(len(form.getlist(k)) != 1 for k in form):
            raise HTTPException(400, 'قائمة البدلات غير مكتملة.')
        try:
            with SessionLocal.begin() as db:
                run_id = save_allowances(db, item_id=item_id, amounts={k: str(form.get(k, '')) for k in KINDS},
                    other_note=str(form.get('other_note', '')),
                    identity=dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
                                  session_version=request.session.get('admin_session_version'),
                                  expected_epoch=getattr(request.state, 'restore_epoch', None)))
        except (ValueError, SQLAlchemyError) as exc:
            # Each failure carries its own code, so the page can say which field to fix instead of one generic line.
            # Only an AllowanceError carries a code the page knows: a database failure carries the driver's own token
            # (a lock timeout arrived as 'e3q8'), which matched no branch, so the page told the clerk to check amounts
            # that were fine (P1).
            # A database failure carries the driver's own token ('e3q8' was a lock timeout), which no branch matches;
            # it is the busy sentence. Everything else keeps its own code, the ceiling included.
            code = 'busy' if isinstance(exc, SQLAlchemyError) else (getattr(exc, 'code', None) or 'save')
            return RedirectResponse(f'/payroll/items/{item_id}/allowances?error={code}', status_code=303)
        return RedirectResponse(f'/payroll/runs/{run_id}', status_code=303)

    return router

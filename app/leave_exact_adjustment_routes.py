# ruff: noqa: B008
"""Exact manual leave-balance adjustment screen: human review then atomic confirmation."""
from datetime import date
from decimal import Decimal
from fractions import Fraction
from fastapi import APIRouter, Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from app.config import settings
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal, engine
from app.dependencies import require_staff_write
from app.leave_exact_adjustment import (ExactAdjustment, adjustment_evidence_digest,
    apply_reviewed_exact_adjustment)
from app.leave_exact_amount import display_days
from app.leave_exact_read import exact_ledger_balance
from app.leave_policy_store import policy_read_guard
from app.models import AdminAccount, Employee, LeaveType
from app.restore_lock import takes_exclusive_credential_gate


def adjustment_router(templates):
    router = APIRouter()
    signer = URLSafeTimedSerializer(settings.session_secret, salt='exact-adjustment-v1')
    def identity(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
            session_version=request.session.get('admin_session_version'), expected_epoch=request.state.restore_epoch)
    def source(db, employee_id, auth):
        policy_read_guard(db, **auth)
        employee = db.get(Employee, employee_id, populate_existing=True)
        if employee is None:
            raise ValueError('Actual employee required.')
        types = db.scalars(select(LeaveType).where(LeaveType.active, LeaveType.tracks_balance)
            .order_by(LeaveType.id)).all()
        return employee, types
    def proposal_from(values, employee_id):
        return ExactAdjustment(employee_id=employee_id, leave_type_id=int(values['leave_type_id']),
            days_delta=Decimal(values['days_delta']), reason=values['reason'],
            operation_key=values['operation_key'], earning_year=int(values['earning_year']),
            released_on=date.fromisoformat(values['released_on']))
    def render(request, actor, **values):
        context = dict(admin=actor, csrf_token=get_csrf_token(request), employee=None, types=(),
            review=None, saved=None, proof=None, leave_type_id='', days_delta='', earning_year='',
            released_on='', operation_key='', reason='',
            days=lambda value: display_days(Fraction(value)))
        context.update(values)
        response = templates.TemplateResponse(request=request, name='leave_exact_adjustment.html', context=context)
        response.headers['Cache-Control'] = 'no-store'
        return response
    def fail(exc):
        code = getattr(getattr(exc, 'orig', None), 'sqlstate', None)
        raise HTTPException(503 if code == '55P03' else 400,
            'تعذر حفظ التعديل. راجع الرصيد والأدلة والجلسة؛ لا يوجد تعديل جديد محفوظ.',
            headers={'Cache-Control': 'no-store', **({'Retry-After': '3'} if code == '55P03' else {})}) from exc
    root = '/leave/adjustment/{employee_id}'
    @router.get(root)
    def page(request: Request, employee_id: int, admin: AdminAccount = Depends(require_staff_write)):
        try:
            with SessionLocal() as db:
                employee, types = source(db, employee_id, identity(request, admin))
                return render(request, admin.username, employee=employee, types=types)
        except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            fail(exc)
    @router.post(root + '/review', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def review(request: Request, employee_id: int, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope['path'] != f'/leave/adjustment/{employee_id}/review':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            fields = {'csrf_token', 'leave_type_id', 'days_delta', 'earning_year', 'released_on',
                'operation_key', 'reason'}
            if set(form) != fields or any(len(form.getlist(k)) != 1 for k in form):
                raise ValueError('Exact adjustment review fields required.')
            values = {k: str(form[k]).strip() for k in form if k != 'csrf_token'}
            auth = identity(request, admin)
            proposal = proposal_from(values, employee_id)
            def read():
                with SessionLocal() as db:
                    employee, types = source(db, employee_id, auth)
                    digest = adjustment_evidence_digest(db, proposal)
                    current = exact_ledger_balance(db, employee_id, proposal.leave_type_id)
                    after = Fraction(current) + Fraction(proposal.days_delta)
                    proof = signer.dumps(dict(employee_id=employee_id, values=values, digest=digest,
                        identity=auth))
                    return render(request, admin.username, employee=employee, types=types, proof=proof,
                        review=dict(current=current, after=after, digest=digest), **values)
            return await run_in_threadpool(read)
        except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            fail(exc)
    @router.post(root + '/confirm', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def confirm(request: Request, employee_id: int, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope['path'] != f'/leave/adjustment/{employee_id}/confirm':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            if (set(form) != {'csrf_token', 'proof', 'human_confirmed'}
                    or any(len(form.getlist(k)) != 1 for k in form)
                    or form['human_confirmed'] != 'yes' or len(str(form['proof'])) > 12000):
                raise ValueError('Explicit adjustment confirmation required.')
            proof = signer.loads(str(form['proof']), max_age=1800)
            auth = identity(request, admin)
            if (type(proof) is not dict or set(proof) != {'employee_id', 'values', 'digest', 'identity'}
                    or proof['identity'] != auth or proof['employee_id'] != employee_id):
                raise ValueError('Adjustment review identity changed.')
            proposal = proposal_from(proof['values'], employee_id)
            def transaction():
                apply_reviewed_exact_adjustment(engine, proposal=proposal, actor_id=auth['actor_id'],
                    session_id=auth['session_id'], session_version=auth['session_version'],
                    reviewed_digest=proof['digest'])
                with SessionLocal() as db:
                    employee, types = source(db, employee_id, auth)
                    after = exact_ledger_balance(db, employee_id, proposal.leave_type_id)
                    return render(request, admin.username, employee=employee, types=types,
                        saved=dict(after=after, operation_key=proposal.operation_key))
            return await run_in_threadpool(transaction)
        except PermissionError as exc:
            raise HTTPException(403, 'تتطلب العملية جلسة مدير موارد بشرية حالية.') from exc
        except (BadSignature, ArithmeticError, ValueError, TypeError, KeyError, AttributeError,
                SQLAlchemyError) as exc:
            fail(exc)
    return router

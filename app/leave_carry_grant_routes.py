# ruff: noqa: B008
"""Carry grant from a completed year: human review then explicit atomic confirmation."""
import json
import logging
from hashlib import sha256
import re
import secrets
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
from app.db import SessionLocal
from app.open_month import today_cairo
from app.dependencies import require_staff_write
from app.write_guards import leave_write_guard
from app.department_workbook_guard import bounded_workbook_operation
from app.leave_policy_store import policy_read_guard
from app.leave_carry_allocation_store import review_carry_allocation, record_carry_allocation
from app.leave_exact_amount import display_days
from app.models import AdminAccount, Employee, LeaveType, LeaveOpeningSelection, LeaveMonthEarning

logger = logging.getLogger(__name__)


def carry_grant_router(templates):
    router = APIRouter()
    signer = URLSafeTimedSerializer(settings.session_secret, salt='carry-grant-v1')
    def identity(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
            session_version=request.session.get('admin_session_version'), expected_epoch=request.state.restore_epoch)
    def source(db, selection_id, leave_type_id, reviewed_on, auth, *, writing):
        (bounded_workbook_operation(leave_write_guard) if writing else policy_read_guard)(db, **auth)
        if re.fullmatch('[0-9a-f]{64}', selection_id) is None:
            raise ValueError('Canonical source selection required.')
        opening = db.get(LeaveOpeningSelection, selection_id, populate_existing=True)
        if opening is None:
            raise ValueError('Confirmed source selection required.')
        employee = db.get(Employee, opening.employee_id, populate_existing=True)
        monthly = db.scalars(select(LeaveMonthEarning).where(LeaveMonthEarning.employee_id == employee.id,
            LeaveMonthEarning.selection_id == selection_id)
            .order_by(LeaveMonthEarning.month_start.desc()).limit(1)).first()
        if monthly is None or monthly.month_start.month != 12:
            raise ValueError('Completed December source required before carry grant.')
        saved = json.loads(monthly.source_json)
        kind = db.get(LeaveType, leave_type_id, populate_existing=True)
        if kind is None or not kind.active or not kind.tracks_balance:
            raise ValueError('Active balance-tracking leave type required.')
        selected = dict(employee_id=employee.id, leave_type_id=kind.id, source_year=monthly.month_start.year,
            selection_id=selection_id, reviewed_on=reviewed_on,
            current_insurance_years={(i, date.fromisoformat(m)): Decimal(v) if v is not None else None
                for i, m, v in saved['current_insurance_years']},
            age_evaluation_dates={date.fromisoformat(m): date.fromisoformat(d)
                for m, d in saved['age_evaluation_dates']}, **auth)
        return selected, employee, kind
    def render(request, actor, **values):
        context = dict(admin=actor, csrf_token=get_csrf_token(request), types=(), review=None, saved=None,
            proof=None, leave_type_id='', available_from='', available_through='', reason='', today='',
            receipt_id=None, reversed=None,
            days=lambda value: display_days(Fraction(value)),
            amount=lambda value: display_days(Fraction(value)))
        context.update(values)
        response = templates.TemplateResponse(request=request, name='leave_carry_grant.html', context=context)
        response.headers['Cache-Control'] = 'no-store'
        return response
    def fail(exc):
        # The screen keeps one sentence, but the reason behind it must reach the log: on the hotel's machine the owner
        # sees only "could not save the grant" and nothing says why (Main, 10 Dec 2026 12:55 AM). Logged, not shown.
        logger.warning('carry grant save refused on /leave/carry-grant: %s: %s', type(exc).__name__, exc)
        code = getattr(getattr(exc, 'orig', None), 'sqlstate', None)
        raise HTTPException(503 if code == '55P03' else 400,
            'تعذر حفظ المنح. راجع مصدر السنة والمدة والجلسة؛ لا يوجد منح جديد محفوظ.',
            headers={'Cache-Control': 'no-store', **({'Retry-After': '3'} if code == '55P03' else {})}) from exc
    def reverse_fail(exc):
        code = getattr(getattr(exc, 'orig', None), 'sqlstate', None)
        raise HTTPException(503 if code == '55P03' else 400,
            'تعذر عكس القرار. راجع أن الرصيد لم يُستخدم وأن السنة لم تُغلق؛ لم يُسجل شيء.',
            headers={'Cache-Control': 'no-store', **({'Retry-After': '3'} if code == '55P03' else {})}) from exc
    root = '/leave/carry-grant/{selection_id}'
    @router.get(root)
    def page(request: Request, selection_id: str, admin: AdminAccount = Depends(require_staff_write)):
        try:
            with SessionLocal() as db:
                auth = identity(request, admin)
                if re.fullmatch('[0-9a-f]{64}', selection_id) is None:
                    raise ValueError('Canonical source selection required.')
                policy_read_guard(db, **auth)
                opening = db.get(LeaveOpeningSelection, selection_id, populate_existing=True)
                if opening is None:
                    raise ValueError('Confirmed source selection required.')
                employee = db.get(Employee, opening.employee_id, populate_existing=True)
                monthly = db.scalars(select(LeaveMonthEarning).where(
                    LeaveMonthEarning.employee_id == employee.id,
                    LeaveMonthEarning.selection_id == selection_id)
                    .order_by(LeaveMonthEarning.month_start.desc()).limit(1)).first()
                if monthly is None or monthly.month_start.month != 12:
                    raise ValueError('Completed December source required before carry grant.')
                types = db.scalars(select(LeaveType).where(LeaveType.active, LeaveType.tracks_balance)
                    .order_by(LeaveType.id)).all()
                return render(request, admin.username, selection_id=selection_id, employee=employee,
                    types=types, source_year=monthly.month_start.year, today=today_cairo().isoformat())
        except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            fail(exc)
    @router.post(root + '/review', dependencies=[Depends(csrf_protect)])
    async def review(request: Request, selection_id: str, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope['path'] != f'/leave/carry-grant/{selection_id}/review':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            if (set(form) != {'csrf_token', 'leave_type_id', 'available_from', 'available_through', 'reason'}
                    or any(len(form.getlist(k)) != 1 for k in form)):
                raise ValueError('Exact carry grant review fields required.')
            values = {k: str(form[k]).strip() for k in form if k != 'csrf_token'}
            leave_type_id = int(values['leave_type_id'])
            start = date.fromisoformat(values['available_from']) if values['available_from'] else None
            end = date.fromisoformat(values['available_through']) if values['available_through'] else None
            reviewed_on = today_cairo()
            auth = identity(request, admin)
            def transaction():
                with SessionLocal() as db:
                    selected, employee, kind = source(db, selection_id, leave_type_id, reviewed_on,
                        auth, writing=True)
                    result = review_carry_allocation(db, source_selection=selected,
                        available_from=start, available_through=end, reason=values['reason'])
                    proof = signer.dumps(dict(selection_id=selection_id, values=values,
                        reviewed_on=reviewed_on.isoformat(), digest=result['reviewed_digest'],
                        operation_id=secrets.token_hex(32), identity=auth))
                    return render(request, admin.username, selection_id=selection_id, employee=employee,
                        kind=kind, source_year=selected['source_year'], review=result, proof=proof,
                        today=reviewed_on.isoformat(), **values)
            return await run_in_threadpool(transaction)
        except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError,
                SQLAlchemyError) as exc:
            fail(exc)
    @router.post(root + '/confirm', dependencies=[Depends(csrf_protect)])
    async def confirm(request: Request, selection_id: str, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope['path'] != f'/leave/carry-grant/{selection_id}/confirm':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            if (set(form) != {'csrf_token', 'proof', 'human_confirmed'}
                    or any(len(form.getlist(k)) != 1 for k in form)
                    or form['human_confirmed'] != 'yes' or len(str(form['proof'])) > 12000):
                raise ValueError('Explicit carry grant confirmation required.')
            proof = signer.loads(str(form['proof']), max_age=1800)
            auth = identity(request, admin)
            if (type(proof) is not dict
                    or set(proof) != {'selection_id', 'values', 'reviewed_on', 'digest', 'operation_id', 'identity'}
                    or proof['identity'] != auth or proof['selection_id'] != selection_id):
                raise ValueError('Carry grant review identity changed.')
            values = proof['values']
            leave_type_id = int(values['leave_type_id'])
            start = date.fromisoformat(values['available_from']) if values['available_from'] else None
            end = date.fromisoformat(values['available_through']) if values['available_through'] else None
            reviewed_on = date.fromisoformat(proof['reviewed_on'])
            def transaction():
                with SessionLocal() as db:
                    selected, employee, kind = source(db, selection_id, leave_type_id, reviewed_on,
                        auth, writing=True)
                    result = record_carry_allocation(db, operation_id=proof['operation_id'],
                        reviewed_digest=proof['digest'], human_confirmed=True, source_selection=selected,
                        available_from=start, available_through=end, reason=values['reason'])
                    response = render(request, admin.username, selection_id=selection_id, employee=employee,
                        kind=kind, source_year=selected['source_year'], saved=result, receipt_id=proof['operation_id'])
                    db.commit()
                    return response
            return await run_in_threadpool(transaction)
        except (BadSignature, ArithmeticError, ValueError, TypeError, KeyError, AttributeError,
                SQLAlchemyError) as exc:
            fail(exc)
    @router.post(root + '/reverse', dependencies=[Depends(csrf_protect)])
    async def reverse(request: Request, selection_id: str, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope['path'] != f'/leave/carry-grant/{selection_id}/reverse':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            if (set(form) != {'csrf_token', 'receipt_id', 'reason', 'human_confirmed'}
                    or any(len(form.getlist(k)) != 1 for k in form)
                    or form['human_confirmed'] != 'yes' or len(str(form['reason'])) > 1100):
                raise ValueError('Explicit reversal confirmation required.')
            receipt_id, reason = str(form['receipt_id']), str(form['reason'])
            operation_id = sha256(('reverse:' + receipt_id).encode()).hexdigest()
            auth = identity(request, admin)

            def transaction():
                from app.leave_grant_reversal import reverse_grant
                from app.models import LeaveCarryAllocation
                with SessionLocal() as db:
                    opening = db.get(LeaveOpeningSelection, selection_id, populate_existing=True)
                    row = db.get(LeaveCarryAllocation, receipt_id, populate_existing=True) if re.fullmatch('[0-9a-f]{64}', receipt_id) else None
                    if opening is None or row is None or row.employee_id != opening.employee_id:
                        raise ValueError('Receipt of this employee required.')
                    result = reverse_grant(db, kind='carry', receipt_id=receipt_id, operation_id=operation_id,
                        reason=reason, human_confirmed=True, **auth)
                    employee = db.get(Employee, row.employee_id, populate_existing=True)
                    kind = db.get(LeaveType, row.leave_type_id, populate_existing=True)
                    response = render(request, admin.username, selection_id=selection_id, employee=employee,
                        kind=kind, source_year=row.source_year, reversed=result)
                    db.commit()
                    return response
            return await run_in_threadpool(transaction)
        except (ArithmeticError, ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            reverse_fail(exc)
    return router

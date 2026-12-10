# ruff: noqa: B008
"""HR explicit manual leave cash-out: review GET/read, review POST, confirm POST.

Mirrors leave_month_earning_routes: signed/session-bound proof, exact form
field allowlists, real CSRF. HR (system_admin) and finance both write here:
require_staff_write admits both, because Mo's decision 25 gives finance the same
writes as HR on every business screen (this header said finance was refused,
which was wrong; security review M1, 4 Dec 2026). Assistant gets 403 from
require_staff_write and keeps read-only report access. The confirmation
transaction runs the exclusive-first credential/restore gate (leave_write_guard) BEFORE
the service takes any table lock.
"""
import secrets
from datetime import date
from fractions import Fraction

from fastapi import APIRouter, Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.department_workbook_guard import bounded_workbook_operation
from app.restore_lock import takes_exclusive_credential_gate
from app.write_guards import leave_write_guard
from app.dependencies import require_staff_write
from app.audit_display import STATUS_LABELS_AR
from app.i18n import translate_text
from app.article_125 import audit, cash_out_year, drawn_year, warning_for
from app.leave_cash_out import apply_cash_out, cancel_cash_out, parse_cash_days, review_cash_out
from app.leave_exact_amount import canonical_amount
from app.models import AdminAccount, Employee, LeaveCashOut, LeaveType, PayrollItem, PayrollRun
from app.open_month import today_cairo


def localized_run_status(status, language):
    """Run status as a label in the request language (a whole option text is one translation node)."""
    return translate_text(STATUS_LABELS_AR.get(status, status), language)


def cash_out_router(templates):
    router = APIRouter()
    signer = URLSafeTimedSerializer(settings.session_secret, salt='leave-cash-out-v1')

    def identity(request, admin):
        return {'actor_id': admin.id, 'session_id': request.session.get('admin_session_id'),
                'session_version': request.session.get('admin_session_version'),
                'expected_epoch': request.state.restore_epoch}

    def render(request, actor, **values):
        context = {'admin': actor, 'csrf_token': get_csrf_token(request),
                   'review': None, 'proof': None, 'saved': None, 'reason': '',
                   'evaluated_on': '', 'days': '', 'leave_types': [], 'payroll_items': [],
                   'selected_type': None, 'selected_item': None, 'article': None,
                   'receipts': [], 'cancelled': None}
        context.update(values)
        language = getattr(request.state, 'language', 'ar')
        # A whole option text is one translation node, so the run status is localized here.
        context['run_status'] = lambda status: localized_run_status(status, language)
        response = templates.TemplateResponse(request=request, name='leave_cash_out.html', context=context)
        response.headers['Cache-Control'] = 'no-store'
        return response

    def fail(exc):
        code = getattr(getattr(exc, 'orig', None), 'sqlstate', None)
        raise HTTPException(status_code=503 if code == '55P03' else 400,
            detail=('حد تاني بيعمل شغل على صرف إجازات الموظف ده دلوقتي. جرّب تاني بعد لحظة.' if code == '55P03'
                    else 'تعذرت مراجعة صرف الإجازة. راجع المصدر والرصيد والجلسة.'),
            headers={'Cache-Control': 'no-store', **({'Retry-After': '3'} if code == '55P03' else {})}) from exc

    def choices(db, employee_id):
        employee = db.get(Employee, employee_id, populate_existing=True)
        if employee is None:
            raise ValueError('Employee required.')
        types = db.scalars(select(LeaveType).where(LeaveType.active.is_(True),
            LeaveType.tracks_balance.is_(True)).order_by(LeaveType.id)).all()
        items = db.execute(select(PayrollItem, PayrollRun).join(
            PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id).where(
            PayrollItem.employee_id == employee_id).order_by(PayrollRun.period_start.desc())).all()
        return employee, types, items

    def recorded(db, employee_id):
        """Every receipt this employee holds, cancelled ones included: the screen has to show what happened to them."""
        return db.scalars(select(LeaveCashOut).where(LeaveCashOut.employee_id == employee_id)
                          .order_by(LeaveCashOut.id.desc())).all()

    root = '/leave/cash-out/{employee_id}'

    @router.get(root)
    def page(request: Request, employee_id: int, admin: AdminAccount = Depends(require_staff_write)):
        try:
            with SessionLocal() as db:
                employee, types, items = choices(db, employee_id)
                return render(request, admin.username, employee=employee,
                              leave_types=types, payroll_items=items, receipts=recorded(db, employee_id),
                              article=warning_for(db, employee_id, drawn_year(today_cairo()), on=today_cairo()))
        except (ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            fail(exc)

    @router.post(root + '/review', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def review(request: Request, employee_id: int, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope.get('path') != f'/leave/cash-out/{employee_id}/review':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            if set(form) != {'csrf_token', 'leave_type_id', 'payroll_item_id', 'days', 'evaluated_on', 'reason'} \
                    or any(len(form.getlist(k)) != 1 for k in form):
                raise ValueError('Exact fields required.')
            leave_type_id = int(str(form['leave_type_id']))
            payroll_item_id = int(str(form['payroll_item_id']))
            days = parse_cash_days(str(form['days']))
            evaluated = date.fromisoformat(str(form['evaluated_on']))
            reason = str(form['reason']).strip()
            if not reason or len(reason) > 1000:
                raise ValueError('Explicit bounded review required.')
            auth = identity(request, admin)
            actor = admin.username

            def transaction():
                with SessionLocal() as db:
                    # Exclusive-first gate before the service takes table locks.
                    bounded_workbook_operation(leave_write_guard)(db, **auth)
                    result = review_cash_out(db, employee_id=employee_id, leave_type_id=leave_type_id,
                        days=days, payroll_item_id=payroll_item_id, evaluated_on=evaluated, **auth)
                    proof = signer.dumps({'employee_id': employee_id, 'leave_type_id': leave_type_id,
                        'payroll_item_id': payroll_item_id, 'days': canonical_amount(days),
                        'evaluated_on': evaluated.isoformat(), 'reason': reason,
                        'digest': result['reviewed_digest'], 'operation_id': secrets.token_hex(32),
                        'identity': auth})
                    employee, types, items = choices(db, employee_id)
                    return render(request, actor, employee=employee, leave_types=types, payroll_items=items,
                                  article=warning_for(
                                      db, employee_id,
                                      cash_out_year(db, employee_id, leave_type_id, evaluated), on=today_cairo()),
                                  review=result, proof=proof, reason=reason,
                                  evaluated_on=evaluated.isoformat(), days=str(form['days']),
                                  selected_type=leave_type_id, selected_item=payroll_item_id)
            return await run_in_threadpool(transaction)
        except (ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            fail(exc)

    @router.post(root + '/confirm', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def confirm(request: Request, employee_id: int, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope.get('path') != f'/leave/cash-out/{employee_id}/confirm':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            if set(form) != {'csrf_token', 'proof', 'human_confirmed'} \
                    or any(len(form.getlist(k)) != 1 for k in form) \
                    or form['human_confirmed'] != 'yes' or len(str(form['proof'])) > 12000:
                raise ValueError('Explicit confirmation required.')
            proof = signer.loads(str(form['proof']), max_age=1800)
            auth = identity(request, admin)
            actor = admin.username
            if (type(proof) is not dict or set(proof) != {'employee_id', 'leave_type_id', 'payroll_item_id',
                    'days', 'evaluated_on', 'reason', 'digest', 'operation_id', 'identity'}
                    or proof['identity'] != auth or proof['employee_id'] != employee_id):
                raise ValueError('Review identity changed.')

            def transaction():
                with SessionLocal() as db:
                    # Exclusive-first gate before the service takes table locks.
                    bounded_workbook_operation(leave_write_guard)(db, **auth)
                    result = apply_cash_out(db, operation_id=proof['operation_id'],
                        reviewed_digest=proof['digest'], human_confirmed=True, reason=proof['reason'],
                        employee_id=employee_id, leave_type_id=proof['leave_type_id'],
                        days=Fraction(proof['days']), payroll_item_id=proof['payroll_item_id'],
                        evaluated_on=date.fromisoformat(proof['evaluated_on']), **auth)
                    # The warning never stops a payment, so the record of it being shown is what keeps the decision
                    # visible afterwards (Main, 8 Dec 2026). It is judged on the year the payment draws from, which is
                    # the year the clerk settled on, not today's year (reviewer 3 through Main, 8 Dec 2026).
                    settled_on = date.fromisoformat(proof['evaluated_on'])
                    judged_year = cash_out_year(db, employee_id, proof['leave_type_id'], settled_on)
                    shown = warning_for(db, employee_id, judged_year, on=today_cairo())
                    if shown is not None and shown.warn:
                        audit(db, actor=actor, employee_id=employee_id, year=judged_year, warning=shown,
                              where="A cash payment went ahead with the article 125 warning shown.")
                    employee, types, items = choices(db, employee_id)
                    response = render(request, actor, employee=employee, leave_types=types,
                                      payroll_items=items, saved=result, article=shown)
                    db.commit()
                    return response
            return await run_in_threadpool(transaction)
        except (BadSignature, ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            fail(exc)

    @router.post(root + '/receipts/{receipt_id}/cancel', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def cancel(request: Request, employee_id: int, receipt_id: str,
                     admin: AdminAccount = Depends(require_staff_write)):
        """Reverse a recorded cash-out: the days come back through a counter credit, the receipt is never deleted.

        The receipt stays, its debit stays, and the reversal is a written record. Without this door the only way back
        from a receipt entered by mistake was the database (Main, 10 Dec 2026).
        """
        if request.scope.get('path') != f'/leave/cash-out/{employee_id}/receipts/{receipt_id}/cancel':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            form = await request.form()
            # The reason is checked here as well as in the service: the page has to answer a blank box with a message
            # the clerk can act on, not with a busy answer from the write gate.
            if set(form) != {'csrf_token', 'reason'} or any(len(form.getlist(k)) != 1 for k in form) \
                    or not str(form['reason']).strip() or len(str(form['reason'])) > 1000:
                raise ValueError('Explicit written reason required.')
            auth = identity(request, admin)

            def transaction():
                with SessionLocal() as db:
                    bounded_workbook_operation(leave_write_guard)(db, **auth)
                    row = db.get(LeaveCashOut, receipt_id, populate_existing=True)
                    if row is None or row.employee_id != employee_id:
                        raise ValueError('Cash-out receipt not found for this employee.')
                    result = cancel_cash_out(db, operation_id=receipt_id, reason=str(form['reason']), **auth)
                    employee, types, items = choices(db, employee_id)
                    response = render(request, admin.username, employee=employee, leave_types=types,
                                      payroll_items=items, receipts=recorded(db, employee_id), cancelled=result)
                    db.commit()
                    return response
            return await run_in_threadpool(transaction)
        except (ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError) as exc:
            fail(exc)

    return router

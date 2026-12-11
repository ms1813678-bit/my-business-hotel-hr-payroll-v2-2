# ruff: noqa: B008
"""Termination annual-leave decision screen: information plus one audit record.

HR and finance write here, the roles require_staff_write opens the page to (Mo, 3 Dec 2026 22:58:13); real CSRF, exact form
fields, signed one-time operation token.
The cap is the remaining annual balance through the last work day from the
existing projection kernel (see leave_termination_decision). It posts nothing:
no ledger row, no payroll line, no clearance form. The amount is information only.
The clearance dues screens (item 9) are not built, so nothing feeds dues yet.
"""
import re
import secrets
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.department_workbook_guard import bounded_workbook_operation
from app.write_guards import leave_write_guard
from app.dependencies import require_staff_write
from app.leave_exact_amount import canonical_amount
from app.leave_termination_decision import (MODES, deduction_amount, basis_for, basis_sha256, basis_snapshot, decide_days,
    employee_of_selection, information_amount, latest_decision, payroll_choices, record_decision,
    through_date_information)
from app.leave_exact_amount import display_days
from app.models import AdminAccount
from app.restore_lock import takes_exclusive_credential_gate

CHANGED = 'تغيرت القيم بعد المعاينة (القرار أو الأيام أو بند الراتب أو السبب). عاين من جديد قبل الحفظ.'
BASIS = 'تغير أساس الراتب بعد المعاينة. عاين من جديد قبل الحفظ.'
BOUND_KEYS = ('mode', 'days', 'payroll_item_id', 'reason')
ERROR = 'تعذر حفظ قرار الإجازة السنوية. راجع التاريخ والرصيد والأيام.'
ALERTS_ACK_REQUIRED = 'قبل حفظ المخالصة لازم تأكيد إنك راجعت التنبيهات الظاهرة فوق.'


def termination_decision_router(templates):
    router = APIRouter()
    signer = URLSafeTimedSerializer(settings.session_secret, salt='leave-termination-decision-v1')
    root = '/leave/termination-decision/{selection_id}'

    def identity(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
            session_version=request.session.get('admin_session_version'),
            expected_epoch=request.state.restore_epoch)

    def parse_selection(selection_id):
        if re.fullmatch('[0-9a-f]{64}', selection_id) is None:
            raise ValueError('Canonical source selection required.')

    def parse_end(value):
        if not isinstance(value, str) or re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}', value) is None:
            raise ValueError('Explicit recorded final work date required.')
        return date.fromisoformat(value)

    def parse_item(value):
        if value in (None, ''):
            return None
        if not re.fullmatch('[1-9][0-9]{0,9}', str(value)):
            raise ValueError('Payroll item must be a positive integer.')
        return int(value)

    def render(request, admin, **values):
        context = dict(admin=admin, csrf_token=get_csrf_token(request), employee=None,
            selection_id='', end_work_date='', info=None, items=(), payroll_item_id='',
            mode='none', days='', preview_days=None, amount=None, deduction=None, saved=None, last=None,
            reason='', token='', blockers=(), basis=None, alerts=())
        context.update(values)
        response = templates.TemplateResponse(request=request,
            name='leave_termination_decision.html', context=context)
        response.headers['Cache-Control'] = 'no-store'
        return response

    def view(request, admin, db, selection_id, end, payroll_item_id, mode, days, reason='', saved=None):
        employee = employee_of_selection(db, selection_id)
        auth = identity(request, admin)
        info = through_date_information(db, selection_id=selection_id, employee=employee, end=end,
            identity=auth)
        try:
            preview = decide_days(mode, days, info['cap'])
        except ValueError:
            preview = None
        item_id = parse_item(payroll_item_id)
        item = basis_for(db, employee, item_id)
        amount = information_amount(preview, item) if preview is not None else None
        deduction = deduction_amount(info, item)
        last = latest_decision(db, employee.id, end)
        # The token binds this exact review: selection, end, session, the evidence digest and
        # cap that were shown, and the decision this save would replace.
        shown = basis_snapshot(db, item)
        bind = dict(mode=mode, days=days, payroll_item_id=item_id, reason=reason,
            basis_sha256=basis_sha256(shown))
        token = signer.dumps({'bind': bind, 'selection_id': selection_id, 'end': end.isoformat(),
            'operation_id': secrets.token_hex(32), 'identity': auth,
            'evidence_sha256': info['evidence'].evidence_sha256, 'cap': canonical_amount(info['cap']),
            'previous_operation_id': last['operation_id'] if last else None})
        from app.leave_termination_routes import ISSUE_ALERTS

        # The same alerts the evidence screen shows, under the heading that says they need a review before approval.
        alerts = [ISSUE_ALERTS[issue] for issue in getattr(info['evidence'], 'issues', ()) if issue in ISSUE_ALERTS]
        return render(request, admin.username, employee=employee, selection_id=selection_id,
            end_work_date=end.isoformat(), info=info, blockers=info['blockers'], alerts=alerts,
            items=payroll_choices(db, employee.id), payroll_item_id=str(item_id or ''),
            mode=mode, days=days, preview_days=display_days(preview) if preview is not None else None,
            amount=amount, deduction=deduction, basis=shown, saved=saved, last=last, reason=reason,
            token=token)

    @router.get(root)
    @takes_exclusive_credential_gate
    def page(request: Request, selection_id: str, end_work_date: str | None = None,
             payroll_item_id: str | None = None, mode: str = 'none', days: str = '',
             admin: AdminAccount = Depends(require_staff_write)):
        try:
            parse_selection(selection_id)
            if mode not in MODES or len(days) > 130:
                raise ValueError('Decision must be none, all or days.')
            with SessionLocal() as db, db.no_autoflush:
                if end_work_date is None:
                    return render(request, admin.username, selection_id=selection_id,
                        employee=employee_of_selection(db, selection_id))
                return view(request, admin, db, selection_id, parse_end(end_work_date),
                    payroll_item_id, mode, days)
        except (ValueError, TypeError, SQLAlchemyError) as exc:
            raise HTTPException(400, ERROR) from exc

    @router.post(root, dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def save(request: Request, selection_id: str,
                   admin: AdminAccount = Depends(require_staff_write)):
        if request.scope.get('path') != f'/leave/termination-decision/{selection_id}':
            raise HTTPException(400, 'Canonical operation path required.')
        try:
            parse_selection(selection_id)
            form = await request.form()
            base = {'csrf_token', 'end_work_date', 'mode', 'days', 'payroll_item_id', 'reason',
                    'operation_token', 'intent'}
            if not base <= set(form) <= base | {'human_confirmed', 'alerts_acknowledged'} \
                    or any(len(form.getlist(k)) != 1 for k in form) \
                    or form['intent'] not in ('preview', 'save') or len(str(form['operation_token'])) > 4000:
                raise ValueError('Exact fields required.')
            save_it = form['intent'] == 'save'
            if save_it and form.get('human_confirmed') != 'yes':
                raise ValueError('Explicit confirmation required.')
            if save_it and form.get('alerts_acknowledged') != 'yes':
                # The acknowledgment gates the calculation itself, and nothing else on any other screen.
                raise HTTPException(400, ALERTS_ACK_REQUIRED)
            end = parse_end(str(form['end_work_date']))
            mode, days = str(form['mode']), str(form['days'])
            if mode not in MODES or len(days) > 130:
                raise ValueError('Decision must be none, all or days.')
            item_id = parse_item(str(form['payroll_item_id']))
            reason, actor, auth = str(form['reason']), admin.username, identity(request, admin)
            proof = signer.loads(str(form['operation_token']), max_age=1800)
            if (type(proof) is not dict or set(proof) != {'selection_id', 'end', 'operation_id', 'identity',
                    'evidence_sha256', 'cap', 'previous_operation_id', 'bind'}
                    or proof['selection_id'] != selection_id or proof['end'] != end.isoformat()
                    or proof['identity'] != auth):
                raise ValueError('Review identity changed.')

            bound = proof['bind'] if type(proof) is dict else None
            submitted = dict(mode=mode, days=days, payroll_item_id=item_id, reason=reason)
            if save_it and (type(bound) is not dict or any(bound.get(k) != submitted[k] for k in BOUND_KEYS)):
                raise HTTPException(400, CHANGED)

            def transaction():
                with SessionLocal() as db:
                    bounded_workbook_operation(leave_write_guard)(db, **auth)
                    employee = employee_of_selection(db, selection_id)
                    if not save_it:
                        # Preview: same values, nothing written.
                        return view(request, admin, db, selection_id, end, str(item_id or ''), mode, days,
                            reason=reason)
                    saved, _created = record_decision(db, selection_id=selection_id, employee=employee,
                        end=end, mode=mode, days_text=days, payroll_item_id=item_id, reason=reason,
                        actor=actor, operation_id=proof['operation_id'],
                        previous_operation_id=proof['previous_operation_id'],
                        reviewed_evidence_sha256=proof['evidence_sha256'], reviewed_cap=proof['cap'],
                        identity=auth, reviewed_basis_sha256=bound['basis_sha256'],
                        alerts_acknowledged_at=datetime.now(UTC).isoformat())
                    # Render first, commit after: a render failure rolls back, and a lost
                    # response is safe to retry because the same operation id is idempotent.
                    response = view(request, admin, db, selection_id, end, str(item_id or ''), mode, days,
                        reason=reason, saved=saved)
                    db.commit()
                    return response
            return await run_in_threadpool(transaction)
        except (BadSignature, ValueError, TypeError, KeyError, SQLAlchemyError) as exc:
            raise HTTPException(400, BASIS if 'Payroll basis changed' in str(exc) else ERROR) from exc

    return router

# ruff: noqa: B008
"""مراجعة أثر تغيير الفئة على إجازات 2026 (Mo's answer 2 to question 9, 30 Nov 2026, relayed by Main; screen option 2).

Preview (read only) -> frozen review batch -> HR manager decision per employee. Every route opens to HR and finance
(require_staff_write) and the decision service accepts both, so whoever opens the screen can decide on it (Mo, 3 Dec 2026 22:58:13).
A decision never edits a record: an accepted employee is applied through the month correction."""
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text, select
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.dependencies import require_staff_write
from app.leave_tier_recalc import RecalcRefused, compute_impact, create_batch, decide_employee, read_batch, reported
from app.models import AdminAccount, Employee
from app.restore_lock import takes_exclusive_credential_gate

YEAR = 2026
FAIL = 'تعذرت العملية. لم يتغير أي رصيد. راجع الجلسة وأعد المحاولة.'
BUSY = 'النظام مشغول بعملية أخرى. لم يتغير أي رصيد. أعد المحاولة بعد لحظات.'
HEX64 = re.compile('[0-9a-f]{64}')


def days(value):
    """Two decimals, rounded only for display; the exact fraction stays in the batch."""
    with localcontext() as ctx:
        ctx.prec = 60
        fraction = Fraction(value)
        return str((Decimal(fraction.numerator) / Decimal(fraction.denominator)).quantize(Decimal('0.01'), ROUND_HALF_UP))


def signed(value):
    text = days(value)
    return text if text.startswith('-') or Fraction(value) == 0 else '+' + text


def employees_view(db, entries):
    """entries: dicts with employee_id, month_start, old/new/delta (fraction text or None), state, reason, tier fields."""
    ids = sorted({e['employee_id'] for e in entries})
    people = {p.id: p for p in db.scalars(select(Employee).where(Employee.id.in_(ids or [0])))}
    cards = []
    for employee_id in ids:
        rows = [e for e in entries if e['employee_id'] == employee_id]
        actionable = [r for r in rows if r['state'] == 'actionable']
        total = sum((Fraction(r['delta']) for r in actionable), Fraction())
        cards.append(dict(employee_id=employee_id, code=people[employee_id].code, name=people[employee_id].full_name,
            rows=[dict(r, old_text=days(r['old']) if r['old'] else None, new_text=days(r['new']) if r['new'] else None,
                       delta_text=signed(r['delta']) if r['delta'] else None, negative=bool(r['delta']) and Fraction(r['delta']) < 0,
                       month=r['month_start'].strftime('%Y-%m')) for r in rows],
            total_text=signed(total) if actionable else None, total_negative=total < 0,
            applicable=any(r['state'] == 'actionable' for r in rows)))
    return cards


def batch_values(batch_id, auth):
    with SessionLocal() as db:
        db.execute(text("SET LOCAL lock_timeout = '3s'"))
        batch, items, decisions = read_batch(db, batch_id)
        entries = [dict(id=i.id, employee_id=i.employee_id, month_start=i.month_start, state=i.state, old=i.old_amount,
                        new=i.new_amount, delta=i.delta, reason=i.blocked_reason, switch_day=i.switch_day,
                        tier_from=i.tier_from, tier_to=i.tier_to,
                        decision=(decisions[i.id].decision, decisions[i.id].outcome, decisions[i.id].error_code)
                        if i.id in decisions else None) for i in items]
        cards = employees_view(db, entries)
        for card in cards:
            card['pending'] = any(r['state'] == 'actionable' and r['decision'] is None for r in card['rows'])
        return dict(cards=cards, batch_id=batch.id, short_id=batch.id[:12], created_at=batch.created_at, counts={})

def leave_tier_recalc_router(templates):
    router = APIRouter()

    def identity(request, admin):
        return dict(actor_id=admin.id, session_id=request.session.get('admin_session_id'),
                    session_version=request.session.get('admin_session_version'), expected_epoch=request.state.restore_epoch)

    def render(request, admin, *, status=200, error=None, **values):
        response = templates.TemplateResponse(request=request, name='leave_tier_recalc.html', status_code=status,
            context=dict(admin=admin.username, csrf_token=get_csrf_token(request), error=error, year=YEAR, **values))
        response.headers['Cache-Control'] = 'no-store'
        return response

    def refuse(exc):
        busy = getattr(getattr(exc, 'orig', None), 'sqlstate', None) == '55P03'
        raise HTTPException(503 if busy else 400, BUSY if busy else FAIL,
                            headers={'Cache-Control': 'no-store', **({'Retry-After': '3'} if busy else {})}) from exc

    root = '/leave/tier-recalc'

    @router.get(root)
    @takes_exclusive_credential_gate
    async def preview(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        auth = identity(request, admin)

        def work():
            with SessionLocal() as db:
                db.execute(text("SET LOCAL lock_timeout = '3s'"))
                rows = compute_impact(db, year=YEAR, **auth)
                counts = {s: sum(r['state'] == s for r in rows) for s in ('skip', 'unaffected', 'nodiff', 'actionable', 'blocked')}
                return dict(cards=employees_view(db, reported(rows)), counts=counts)
        try:
            values = await run_in_threadpool(work)
        except (ValueError, SQLAlchemyError) as exc:
            refuse(exc)
        return render(request, admin, mode='preview', **values)

    @router.post(root + '/batches', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def create(request: Request, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope['path'] != root + '/batches':
            raise HTTPException(400, 'Canonical operation path required.')
        form = await request.form()
        if set(form) != {'csrf_token'} or len(form.getlist('csrf_token')) != 1:
            raise HTTPException(400, FAIL)
        auth = identity(request, admin)

        def work():
            with SessionLocal() as db:
                db.execute(text("SET LOCAL lock_timeout = '3s'"))
                batch = create_batch(db, year=YEAR, **auth)
                batch_id = batch.id
                db.commit()
                return batch_id
        try:
            batch_id = await run_in_threadpool(work)
        except RecalcRefused as exc:
            return render(request, admin, mode='preview', cards=[], counts={}, error_code=exc.code, status=400)
        except (ValueError, SQLAlchemyError) as exc:
            refuse(exc)
        return RedirectResponse(f'{root}/batches/{batch_id}', status_code=303)

    @router.get(root + '/batches/{batch_id}')
    @takes_exclusive_credential_gate
    async def batch(request: Request, batch_id: str, admin: AdminAccount = Depends(require_staff_write)):
        if HEX64.fullmatch(batch_id) is None:
            raise HTTPException(404, 'Not found.')
        try:
            values = await run_in_threadpool(batch_values, batch_id, identity(request, admin))
        except RecalcRefused:
            raise HTTPException(404, 'Not found.')
        except (ValueError, SQLAlchemyError) as exc:
            refuse(exc)
        return render(request, admin, mode='batch', **values)

    @router.post(root + '/batches/{batch_id}/decide', dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def decide(request: Request, batch_id: str, admin: AdminAccount = Depends(require_staff_write)):
        if request.scope['path'] != f'{root}/batches/{batch_id}/decide' or HEX64.fullmatch(batch_id) is None:
            raise HTTPException(400, 'Canonical operation path required.')
        form = await request.form()
        fields = {'csrf_token', 'employee_id', 'decision', 'reason', 'human_confirmed'}
        if set(form) - fields or any(len(form.getlist(k)) != 1 for k in form) or form.get('human_confirmed') != 'yes':
            raise HTTPException(400, FAIL)
        raw = str(form.get('employee_id', ''))
        if re.fullmatch('[1-9][0-9]{0,9}', raw) is None or form.get('decision') not in ('accepted', 'rejected'):
            raise HTTPException(400, FAIL)
        auth = identity(request, admin)

        def work():
            with SessionLocal() as db:
                db.execute(text("SET LOCAL lock_timeout = '3s'"))
                outcome = decide_employee(db, batch_id=batch_id, employee_id=int(raw), decision=str(form['decision']),
                                          reason=str(form.get('reason', '')), **auth)
                db.commit()
                return outcome
        try:
            await run_in_threadpool(work)
            values = await run_in_threadpool(batch_values, batch_id, auth)
        except RecalcRefused as exc:
            if exc.code == 'batch':
                raise HTTPException(404, 'Not found.')
            try:
                values = await run_in_threadpool(batch_values, batch_id, auth)
            except RecalcRefused:
                raise HTTPException(404, 'Not found.')
            return render(request, admin, mode='batch', error_code=exc.code, status=400, **values)
        except (ValueError, SQLAlchemyError) as exc:
            refuse(exc)
        return render(request, admin, mode='batch', saved=True, **values)

    return router

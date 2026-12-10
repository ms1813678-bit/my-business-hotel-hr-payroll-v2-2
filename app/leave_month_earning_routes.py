# ruff: noqa: B008
"""HR exact monthly review/commit on saved confirmed export contracts."""
import logging
import re
import secrets
from datetime import date
from fractions import Fraction
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.csrf import csrf_protect, get_csrf_token
from app.db import SessionLocal
from app.department_contract import decode_selection
from app.write_guards import leave_write_guard
from app.dependencies import require_staff_write
from app.leave_exact_amount import display_days
from app.leave_month_earning import (
    apply_annual_release,
    apply_month_earning,
    review_annual_release,
    review_month_earning,
)
from app.models import (
    AdminAccount,
    DepartmentFingerprintPreparation,
    DepartmentPreparationContract,
    DepartmentWorkbookPreparation,
    Employee,
    LeaveOpeningSelection,
)
from app.restore_lock import request_writes, takes_exclusive_credential_gate


# The sentence a hotel user reads for each refusal this page can raise. It used to answer every one of them with
# "review the source, period and session", which names nothing to fix (Main, 10 Dec 2026).
REFUSAL_SENTENCES = (
    ('Resolved source required.',
     'المصدر المختار مش صالح. اختار الشهر والموظفين من شاشة اختيار المصدر تاني، وبعدها افتح المراجعة.'),
    ('Saved current source contract required.',
     'المصدر المحفوظ مش متاح أو اتغيّر بعد ما اتعمل عليه الشهر. اختار المصدر من جديد وافتح المراجعة تاني.'),
    ('Exact selected employee source required.',
     'الموظف ده مش موجود في المصدر المختار، أو متسجل فيه أكتر من مرة. راجع اختيار الموظفين في المصدر.'),
    ('Exact fields required.',
     'الطلب ناقص: لازم تاريخ التقييم وسبب مكتوب ونوع المراجعة، من غير أي حقل زيادة.'),
    ('Explicit bounded review required.',
     'اكتب سبب المراجعة (أقل من ١٠٠٠ حرف) واختار نوع المراجعة، وبعدها ابعت تاني.'),
    ('Explicit confirmation required.',
     'التأكيد ناقص. راجع النتيجة المعروضة، واضغط زر التأكيد بعد ما تعلّم إنك راجعتها.'),
    ('Review identity changed.',
     'المراجعة دي اتغيّرت أو انتهت صلاحيتها. اعمل المراجعة من الأول.'),
)


# The sentences above are authored in Arabic and localized when they are shown: an English page printed an Arabic
# refusal under an English heading (Main, 10 Dec 2026).
BUSY_SENTENCE = 'المراجعة مشغولة بحفظ تاني في نفس اللحظة. استنى ثانيتين وجرب تاني.'
REFUSED_SENTENCE = 'تعذرت مراجعة الاستحقاق: %s'
DATABASE_SENTENCE = 'تعذرت مراجعة الاستحقاق بسبب خطأ في قاعدة البيانات. مفيش حاجة اتسجلت. جرب تاني.'


def refusal_message(exc, language='ar') -> tuple[int, str]:
    """(status, sentence in the page's language) for a refused earning review, naming the reason to act on."""
    from app.i18n import translate_text
    code = getattr(getattr(exc, 'orig', None), 'sqlstate', None)
    detail = str(exc).strip()
    sentence = next((text for marker, text in REFUSAL_SENTENCES if marker in detail), '')
    if sentence:
        # The engine's own words stay underneath, so a reviewer can still find them and nothing is hidden.
        shown = translate_text(sentence, language)
        return (503 if code == '55P03' else 400), (shown if detail == sentence else f'{shown} ({detail})')
    if code == '55P03':
        return 503, translate_text(BUSY_SENTENCE, language)
    if detail and not isinstance(exc, SQLAlchemyError):
        # A refusal this page did not map still says its own words: "review the source and session" named nothing.
        return 400, translate_text(REFUSED_SENTENCE, language) % detail
    return 400, translate_text(DATABASE_SENTENCE, language)


def monthly_earning_router(templates):
    router=APIRouter()
    signer=URLSafeTimedSerializer(settings.session_secret,salt='monthly-exact-earning-v1')
    def identity(request,admin):
        return {'actor_id': admin.id,'session_id': request.session.get('admin_session_id'),
            'session_version': request.session.get('admin_session_version'),'expected_epoch': request.state.restore_epoch}
    def source(db,comparison_id,employee_id,evaluated_on,auth,request):
        if request_writes(request):
            from app.department_workbook_guard import bounded_workbook_operation
            bounded_workbook_operation(leave_write_guard)(db,**auth)
        else:
            from app.leave_policy_store import policy_read_guard
            policy_read_guard(db,**auth)
        if (not isinstance(comparison_id,str) or re.fullmatch('[0-9a-f]{64}',comparison_id) is None
                or type(employee_id) is not int or employee_id<1 or employee_id>2147483647):raise ValueError('Resolved source required.')
        comparison=db.get(DepartmentFingerprintPreparation,comparison_id,populate_existing=True)
        returned=db.get(DepartmentWorkbookPreparation,comparison.return_id,populate_existing=True) if comparison else None
        contract=db.get(DepartmentPreparationContract,returned.export_id,populate_existing=True) if returned else None
        if (comparison is None or comparison.restore_epoch!=auth['expected_epoch'] or contract is None
                or sha256(contract.selection_json.encode()).hexdigest()!=contract.selection_sha256):raise ValueError('Saved current source contract required.')
        selection=decode_selection(contract.selection_json)
        selected=[s for s in selection['selection_ids'] if db.get(LeaveOpeningSelection,s).employee_id==employee_id]
        employee=db.get(Employee,employee_id,populate_existing=True)
        if len(selected)!=1 or employee is None:raise ValueError('Exact selected employee source required.')
        return dict(selection_id=selected[0],month_start=selection['month_start'],evaluated_on=evaluated_on,
            current_insurance_years={k:v for k,v in selection['current_insurance_years'].items() if k[0]==employee_id},
            age_evaluation_dates=selection['age_evaluation_dates'],**auth),employee
    def render(request,actor,**values):
        context={'admin': actor,'csrf_token': get_csrf_token(request),'display_days': display_days,'Fraction': Fraction,
            'review': None,'proof': None,'saved': None,'reason': '','mode': 'earning','evaluated_on': ''}
        context.update(values)
        response=templates.TemplateResponse(request=request,name='leave_month_earning.html',context=context)
        response.headers['Cache-Control']='no-store';return response
    def fail(exc, language='ar'):
        status, message = refusal_message(exc, language)
        raise HTTPException(status_code=status, detail=message,
            headers={'Cache-Control':'no-store',**({'Retry-After':'3'} if status == 503 else {})}) from exc
    root='/leave/month-review/earning/{comparison_id}/{employee_id}'
    @router.get(root)
    def page(request:Request,comparison_id:str,employee_id:int,admin:AdminAccount=Depends(require_staff_write)):
        try:
            with SessionLocal() as db:
                auth=identity(request,admin)
                _selection,employee=source(db,comparison_id,employee_id,None,auth,request)
                return render(request,admin.username,comparison_id=comparison_id,employee=employee)
        except (ValueError,TypeError,KeyError,AttributeError,SQLAlchemyError) as exc:fail(exc,getattr(request.state,'language','ar'))
    @router.post(root+'/review',dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def review(request:Request,comparison_id:str,employee_id:int,admin:AdminAccount=Depends(require_staff_write)):
        if request.scope.get('path')!=f'/leave/month-review/earning/{comparison_id}/{employee_id}/review':raise HTTPException(400,'Canonical operation path required.')
        try:
            form=await request.form()
            if set(form)!={'csrf_token','evaluated_on','reason','mode'} or any(len(form.getlist(k))!=1 for k in form):raise ValueError('Exact fields required.')
            evaluated=date.fromisoformat(str(form['evaluated_on']));reason=str(form['reason']).strip();mode=str(form['mode'])
            if not reason or len(reason)>1000 or mode not in {'earning','release'}:raise ValueError('Explicit bounded review required.')
            auth=identity(request,admin);actor=admin.username
            def transaction():
                with SessionLocal() as db:
                    selection,employee=source(db,comparison_id,employee_id,evaluated,auth,request)
                    result=(review_month_earning if mode=='earning' else review_annual_release)(db,**selection)
                    proof=signer.dumps({'comparison_id': comparison_id,'employee_id': employee_id,'evaluated_on': evaluated.isoformat(),'reason': reason,
                        'mode': mode,'digest': result['reviewed_digest'],'operation_id': secrets.token_hex(32),'identity': auth})
                    return render(request,actor,comparison_id=comparison_id,employee=employee,**{'review': result,'proof': proof,'reason': reason,'mode': mode,'evaluated_on': evaluated.isoformat()})
            return await run_in_threadpool(transaction)
        except (ValueError,TypeError,KeyError,AttributeError,SQLAlchemyError) as exc:fail(exc,getattr(request.state,'language','ar'))
    @router.post(root+'/confirm',dependencies=[Depends(csrf_protect)])
    @takes_exclusive_credential_gate
    async def confirm(request:Request,comparison_id:str,employee_id:int,admin:AdminAccount=Depends(require_staff_write)):
        if request.scope.get('path')!=f'/leave/month-review/earning/{comparison_id}/{employee_id}/confirm':raise HTTPException(400,'Canonical operation path required.')
        try:
            form=await request.form()
            if set(form)!={'csrf_token','proof','human_confirmed'} or any(len(form.getlist(k))!=1 for k in form) or form['human_confirmed']!='yes' or len(str(form['proof']))>12000:raise ValueError('Explicit confirmation required.')
            proof=signer.loads(str(form['proof']),max_age=1800);auth=identity(request,admin);actor=admin.username
            if (type(proof) is not dict or set(proof)!={'comparison_id','employee_id','evaluated_on','reason','mode','digest','operation_id','identity'}
                    or proof['identity']!=auth or proof['comparison_id']!=comparison_id or proof['employee_id']!=employee_id
                    or proof['mode'] not in {'earning','release'}):raise ValueError('Review identity changed.')
            def transaction():
                # The automatic pass marks the grants that are due for exclusion BEFORE the month or year figure is
                # recorded, so the close sees every mark; it never records the exclusion itself, which is the
                # manager's reviewed decision (Main, 9 Dec 2026). Its own session and transaction, so the close
                # reads a clean table; a failure is logged and never stops the close.
                from app.leave_carry_expiry_auto import run_due_marks
                try:
                    run_due_marks()
                except Exception:  # noqa: BLE001
                    logging.getLogger(__name__).exception(
                        "Marking due expired grants before month close failed; the close continues on the ledger as it stands.")
                with SessionLocal() as db:
                    selection,employee=source(db,comparison_id,employee_id,date.fromisoformat(proof['evaluated_on']),auth,request)
                    result=(apply_month_earning if proof['mode']=='earning' else apply_annual_release)(db,operation_id=proof['operation_id'],
                        reviewed_digest=proof['digest'],human_confirmed=True,reason=proof['reason'],**selection)
                    response=render(request,actor,comparison_id=comparison_id,employee=employee,saved=result)
                    db.commit()
                    return response
            return await run_in_threadpool(transaction)
        except (BadSignature,ValueError,TypeError,KeyError,AttributeError,SQLAlchemyError) as exc:fail(exc,getattr(request.state,'language','ar'))
    return router

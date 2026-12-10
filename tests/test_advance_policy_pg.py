# ruff: noqa: F811
"""Future-only advance settings on a freshly migrated disposable PostgreSQL DB."""
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select,text
from sqlalchemy.exc import DBAPIError

from app.advance_policy import current_policy
from app.advance_workflow import create_advance,approve_advance,mark_advance_paid
from app.models import AdminAccount,AdvancePolicyChange,AdvanceRequest,Employee
from tests.test_g4_payroll_real_pg_flow import pgapp,_csrf,_login  # noqa: F401


@pytest.fixture(autouse=True)
def setup(pgapp,monkeypatch):
    monkeypatch.setattr('app.advance_policy_routes.SessionLocal',pgapp.factory)
    monkeypatch.setattr('app.advance_workflow.today_cairo',lambda:date(2026,11,17))


def change(c,ordinary='30',exceptional='60',reason='Synthetic changed policy',expected=''):
    tok=_csrf(c.get('/settings/advance-policy'))
    return c.post('/settings/advance-policy',data=dict(csrf_token=tok,ordinary=ordinary,exceptional=exceptional,reason=reason,expected_id=expected),follow_redirects=False)


def create(db,employee_id,amount='1600',**kw):
    return create_advance(db,employee_id=employee_id,request_date=date(2026,11,17),amount=D(amount),reason='Synthetic',advance_type='regular',actor='pg-admin',**kw)


def test_future_only_snapshot_survives_approval_and_payment_after_reset(pgapp):
    c=pgapp;_login(c)
    with c.factory.begin() as db:
        employee_id=db.scalar(select(Employee.id))
        old=create(db,employee_id,'1400');old_id=old.id
    assert 'saved=1' in change(c).headers['location']
    with c.factory.begin() as db:
        old=db.get(AdvanceRequest,old_id)
        assert (old.ordinary_percent_snapshot,old.exceptional_percent_snapshot)==(D(25),D(100))
        old.status='rejected'; db.flush()
        new=create(db,employee_id,'1700');new_id=new.id
        assert (new.ordinary_percent_snapshot,new.exceptional_percent_snapshot)==(D(30),D(60))
        policy_id=current_policy(db)[2]
    assert 'saved=1' in change(c,'25','100',expected=str(policy_id),reason='Synthetic reset').headers['location']
    with c.factory.begin() as db:
        new=db.get(AdvanceRequest,new_id)
        approve_advance(db,new,'pg-admin');db.flush();db.refresh(new)
        assert new.status=='approved'
        mark_advance_paid(db,new,'pg-admin',paid_on=date(2026,11,17),today=date(2026,11,17))
        assert new.status=='paid'
        assert new.ordinary_percent_snapshot==30
    with pytest.raises(DBAPIError):
        with c.factory.begin() as db:
            db.execute(text('UPDATE advance_requests SET ordinary_percent_snapshot=25 WHERE id=:i'),{'i':new_id})


@pytest.mark.parametrize('ordinary,exceptional,reason',[('0','50','r'),('101','101','r'),('30','20','r'),('NaN','50','r'),('25.001','50','r'),('25','50',' '),('-1','50','r')])
def test_invalid_changes_leave_no_policy(pgapp,ordinary,exceptional,reason):
    c=pgapp;_login(c)
    assert 'error=save' in change(c,ordinary,exceptional,reason).headers['location']
    with c.factory() as db:assert list(db.scalars(select(AdvancePolicyChange)))==[]


def test_finance_allowed_assistant_denied_and_stale_form_refused(pgapp):
    c=pgapp;_login(c)
    with c.factory.begin() as db:db.scalar(select(AdminAccount)).role='finance'
    assert 'saved=1' in change(c).headers['location']
    assert 'error=save' in change(c,'35','65').headers['location']
    with c.factory.begin() as db:db.scalar(select(AdminAccount)).role='assistant_manager'
    assert c.get('/settings/advance-policy').status_code==403
    assert c.post('/settings/advance-policy',data={}).status_code==403


def test_audit_append_only_and_reason_visible(pgapp):
    from app.models import AuditLog
    c=pgapp;_login(c)
    assert 'saved=1' in change(c).headers['location']
    html=c.get('/settings/advance-policy').text
    assert 'Synthetic changed policy' in html and 'pg-admin' in html
    with c.factory() as db:
        audit=db.scalar(select(AuditLog).where(AuditLog.action=='advance_policy_changed'))
        assert audit.old_value=='25.00/100.00' and audit.new_value=='30.00/60.00'
    with pytest.raises(DBAPIError):
        with c.factory.begin() as db:db.execute(text('DELETE FROM advance_policy_changes'))
    with pytest.raises(DBAPIError):
        with c.factory.begin() as db:db.execute(text('TRUNCATE advance_policy_changes'))


def test_setting_csrf_and_live_preview_markup(pgapp):
    c=pgapp;_login(c)
    html=c.get('/settings/advance-policy').text
    # Amounts on a screen go through fmt_money: thousands separated, two decimals (Mo's rule). The preview used to
    # print 1500.00 and the test pinned the unformatted number (Main, 10 Dec 2026, 03:31).
    assert '1,500.00' in html and '6,000.00' in html and 'reset-policy' in html
    r=c.post('/settings/advance-policy',data=dict(csrf_token='bad',ordinary='30',exceptional='60',reason='Synthetic',expected_id=''))
    assert r.status_code==403


def test_old_pending_request_keeps_old_rates_through_approval_and_payment(pgapp):
    c=pgapp;_login(c)
    with c.factory.begin() as db:
        employee_id=db.scalar(select(Employee.id))
        old_id=create(db,employee_id,'1400').id
    assert 'saved=1' in change(c,'10','20').headers['location']
    with c.factory.begin() as db:
        old=db.get(AdvanceRequest,old_id)
        approve_advance(db,old,'pg-admin');db.flush();db.refresh(old)
        assert old.status=='approved'
        mark_advance_paid(db,old,'pg-admin',paid_on=date(2026,11,17),today=date(2026,11,17))
        assert (old.status,old.ordinary_percent_snapshot,old.exceptional_percent_snapshot)==('paid',D(25),D(100))

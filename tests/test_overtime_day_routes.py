"""Actual FastAPI dependency/CSRF routes with migrated PG and signed live session.

Uses a dedicated test app mounting the unregistered router, not product login.
The real get_current_admin resolves the signed live DB session on every request.
"""
import base64,json,re
from decimal import Decimal
import pytest
from itsdangerous import TimestampSigner
from datetime import date,datetime
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import select,func
from app.db import get_db
from app.models import AdminAccount,AuditLog,OvertimeDayAward,OvertimeDayReviewReceipt,PayrollItem,PayrollRun
from app.payroll_math import money
from app.payroll_workflow import recompute_payroll_item
from tests.test_overtime_day_concurrency import committed_day  # noqa:F401

def _client_for(Session,auth,monkeypatch):
    """The router on a synthetic signed session, shared by the fixtures below."""
    from app.main import templates
    from app.overtime_day_routes import overtime_day_router
    monkeypatch.setattr('app.overtime_day_routes.SessionLocal',Session)
    application=FastAPI();application.add_middleware(SessionMiddleware,secret_key='synthetic-router-session-only')
    # The product's own language middleware, so a test can read the page in en and zh as well as ar: the router
    # alone renders Arabic and nothing here translated it (reviewer, 11 Dec 2026).
    from app.main import language_middleware
    application.middleware('http')(language_middleware)
    application.include_router(overtime_day_router(templates))
    def db():
        with Session() as session:yield session
    application.dependency_overrides[get_db]=db
    body={'admin_username':'synthetic-ot-race','admin_session_version':auth['session_version'],'admin_session_id':auth['session_id'],'_csrf_token':'synthetic-csrf-only'}
    signed=TimestampSigner('synthetic-router-session-only').sign(base64.b64encode(json.dumps(body).encode())).decode()
    return application,signed


@pytest.fixture
def daily_client(committed_day,monkeypatch):
    Session,auth,item_id,attendance_id=committed_day
    application,signed=_client_for(Session,auth,monkeypatch)
    with TestClient(application) as client:
        client.cookies.set('session',signed)
        yield client,Session,auth,item_id


@pytest.fixture
def two_day_month(committed_day):
    """A draft month whose day figure ends on half a piastre: 6000.60 x 2 / (30 x 8) = 50.005 exactly."""
    from app.models import AttendanceDailyRecord,PayrollItem
    Session,auth,item_id,attendance_id=committed_day
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        item.salary_basis=Decimal('6000.60');item.base_salary=Decimal('6000.60')
        db.add(AttendanceDailyRecord(schedule_source='schedule',employee_id=item.employee_id,work_date=date(2026,2,3),
            status='approved',scheduled_start_at=datetime(2026,2,3,9),scheduled_end_at=datetime(2026,2,3,17),
            approved_clock_in=datetime(2026,2,3,9),approved_clock_out=datetime(2026,2,3,19),worked_minutes=600))
    return Session,auth,item_id


@pytest.fixture
def two_day_client(two_day_month,monkeypatch):
    Session,auth,item_id=two_day_month
    application,signed=_client_for(Session,auth,monkeypatch)
    with TestClient(application) as client:
        client.cookies.set('session',signed)
        yield client,Session,auth,item_id


def form():return dict(csrf_token='synthetic-csrf-only',work_date='2026-02-02',manual_hours='3',reason='Explicit excess reason',predecessor_id='')

@pytest.mark.parametrize('role',['system_admin','finance','assistant_manager'])
def test_actual_role_csrf_review_confirm_replace(daily_client,role):
    client,Session,auth,item_id=daily_client;url=f'/payroll/items/{item_id}/overtime-days'
    with Session.begin() as db:db.get(AdminAccount,auth['actor_id']).role=role
    page=client.get(url)
    if role=='assistant_manager':
        assert page.status_code==403
        assert client.post(url+'/review',data=form()).status_code==403
        return
    assert page.status_code==200 and page.headers['cache-control']=='no-store'
    bad=form();bad.pop('csrf_token')
    assert client.post(url+'/review',data=bad).status_code==403
    capture_form=form()
    capture_form=form()
    reviewed=client.post(url+'/review',data=capture_form);assert reviewed.status_code==200
    match=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',reviewed.text);assert match
    receipt=match.group(1)
    with Session() as db:assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==0
    confirmed=client.post(url+'/confirm',data=dict(csrf_token='synthetic-csrf-only',receipt_id=receipt,human_confirmed='yes'));assert confirmed.status_code==200
    assert '3.000000' in confirmed.text
    fixed=form()|dict(predecessor_id=receipt,manual_hours='2',reason='Correction reason')
    reviewed=client.post(url+'/review',data=fixed);next_id=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',reviewed.text).group(1)
    assert client.post(url+'/confirm',data=dict(csrf_token='synthetic-csrf-only',receipt_id=next_id,human_confirmed='yes')).status_code==200
    with Session() as db:assert db.scalar(select(func.count()).select_from(OvertimeDayAward))==2


def test_duplicate_form_and_session_revocation(daily_client):
    client,Session,auth,item_id=daily_client;url=f'/payroll/items/{item_id}/overtime-days'
    data=form();data['manual_hours']='0.0000001'
    assert client.post(url+'/review',data=data,follow_redirects=False).status_code==303
    with Session() as db:assert db.scalar(select(func.count()).select_from(OvertimeDayReviewReceipt))==0
    from app.models import AdminSession
    with Session.begin() as db:db.delete(db.get(AdminSession,auth['session_id']))
    assert client.get(url).status_code==401



def test_monthly_route_explicit_review_and_source_digest(daily_client):
    from app.models import PayrollItem
    client,Session,auth,item_id=daily_client;url=f'/payroll/items/{item_id}/overtime-days'
    reviewed=client.post(url+'/review',data=form());receipt=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',reviewed.text).group(1)
    client.post(url+'/confirm',data=dict(csrf_token='synthetic-csrf-only',receipt_id=receipt,human_confirmed='yes'))
    page=client.get(url);digest=re.search(r'name="expected_digest" value="([a-f0-9]{64})"',page.text).group(1)
    with Session() as db:assert db.get(PayrollItem,item_id).overtime_amount==0
    response=client.post(url+'/monthly',data=dict(csrf_token='synthetic-csrf-only',expected_digest=digest,human_confirmed='yes'),follow_redirects=False)
    assert response.status_code==303
    with Session() as db:
        item=db.get(PayrollItem,item_id);assert item.overtime_amount==Decimal('75.00') and item.overtime_daily_digest==digest


def test_product_app_daily_review_monthly_and_legacy_bypass(committed_day,monkeypatch):
    from app.main import app
    from app.config import settings
    from app.models import PayrollRun,PayrollItem,AttendanceMonth
    Session,auth,item_id,attendance_id=committed_day
    monkeypatch.setattr('app.overtime_day_routes.SessionLocal',Session);monkeypatch.setattr('app.main.SessionLocal',Session)
    def db():
        with Session() as session:yield session
    app.dependency_overrides[get_db]=db
    with Session.begin() as session:
        item=session.get(PayrollItem,item_id);run=session.get(PayrollRun,item.payroll_run_id);run.overtime_daily_required=True;run_id=run.id
        session.add(AttendanceMonth(period_start=run.period_start,period_end=run.period_end,status='approved',created_by='synthetic'))
    body={'admin_username':'synthetic-ot-race','admin_session_version':auth['session_version'],'admin_session_id':auth['session_id'],'_csrf_token':'synthetic-csrf-only'}
    signed=TimestampSigner(settings.session_secret).sign(base64.b64encode(json.dumps(body).encode())).decode()
    try:
        with TestClient(app) as client:
            client.cookies.set('session',signed)
            # A monthly-only forged update and legacy approve cannot award money.
            bad=client.post(f'/payroll/items/{item_id}/update',data=dict(csrf_token='synthetic-csrf-only',overtime_hours='9'),follow_redirects=False);assert bad.status_code==303
            client.post(f'/payroll/items/{item_id}/overtime-approve',data=dict(csrf_token='synthetic-csrf-only'),follow_redirects=False)
            with Session() as session:assert session.get(PayrollItem,item_id).overtime_amount==0 and session.get(PayrollItem,item_id).overtime_hours==0
            url=f'/payroll/items/{item_id}/overtime-days';reviewed=client.post(url+'/review',data=form())
            assert reviewed.status_code==200
            receipt=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',reviewed.text).group(1)
            client.post(url+'/confirm',data=dict(csrf_token='synthetic-csrf-only',receipt_id=receipt,human_confirmed='yes'))
            page=client.get(url);digest=re.search(r'name="expected_digest" value="([a-f0-9]{64})"',page.text).group(1)
            client.post(url+'/monthly',data=dict(csrf_token='synthetic-csrf-only',expected_digest=digest,human_confirmed='yes'),follow_redirects=False)
            # The run screen records the figures the reviewer saw, and approval compares against that record
            # (RF-2, 8 Dec 2026), so the screen is opened first exactly as HR would.
            assert client.get(f'/payroll/runs/{run_id}').status_code==200
            approved=client.post(f'/payroll/runs/{run_id}/approve',data=dict(csrf_token='synthetic-csrf-only'),follow_redirects=False);assert 'error=' not in approved.headers['location']
            closed=client.post(f'/payroll/runs/{run_id}/close',data=dict(csrf_token='synthetic-csrf-only'),follow_redirects=False);assert 'error=' not in closed.headers['location']
            paid=client.post(f'/payroll/items/{item_id}/payments',data=dict(csrf_token='synthetic-csrf-only',amount='1',paid_date='2026-03-05',method='cash',reference='Synthetic route lifecycle'),follow_redirects=False);assert 'error=' not in paid.headers['location']
            with Session() as session:assert session.get(PayrollItem,item_id).overtime_amount==Decimal('75.00') and session.get(PayrollRun,run_id).status=='closed'
    finally:app.dependency_overrides.clear()

@pytest.mark.parametrize('change',['epoch','session','role'])
def test_between_auth_and_service_changes_refuse(committed_day,monkeypatch,change):
    from app.main import app
    from app.config import settings
    from app.models import AdminSession,SystemSetting
    import app.overtime_day_routes as routes
    Session,auth,item_id,attendance_id=committed_day
    monkeypatch.setattr(routes,'SessionLocal',Session)
    original=routes.prepare_day_award
    def changed(db,**kwargs):
        with Session.begin() as other:
            if change=='epoch':other.merge(SystemSetting(key='restore_epoch',value='synthetic-changed-epoch'))
            elif change=='session':other.delete(other.get(AdminSession,auth['session_id']))
            else:other.get(AdminAccount,auth['actor_id']).role='assistant_manager'
        return original(db,**kwargs)
    monkeypatch.setattr(routes,'prepare_day_award',changed)
    def db():
        with Session() as session:yield session
    app.dependency_overrides[get_db]=db
    body={'admin_username':'synthetic-ot-race','admin_session_version':auth['session_version'],'admin_session_id':auth['session_id'],'_csrf_token':'synthetic-csrf-only'}
    signed=TimestampSigner(settings.session_secret).sign(base64.b64encode(json.dumps(body).encode())).decode()
    try:
        with TestClient(app) as client:
            client.cookies.set('session',signed)
            result=client.post(f'/payroll/items/{item_id}/overtime-days/review',data=form(),follow_redirects=False)
            assert result.status_code==303 and 'error=' in result.headers['location']
        with Session() as session:
            assert session.scalar(select(func.count()).select_from(OvertimeDayReviewReceipt))==0
    finally:app.dependency_overrides.clear()


def test_daily_template_english_chinese_have_no_untranslated_ui():
    from app.main import templates
    from app.i18n import translate_html
    from types import SimpleNamespace as NS
    from datetime import date,datetime,UTC
    from starlette.requests import Request
    request=Request({'type':'http','method':'GET','path':'/','headers':[],'query_string':b'','session':{},'state':{'language':'ar','admin_role':'system_admin'}})
    item=NS(id=1,employee_name_snapshot='Test Employee',employee_code_snapshot='TEST',salary_basis=6000,performance_bonus=1000)
    run=NS(id=1,period_start=date(2026,2,1),period_end=date(2026,2,28),status='draft')
    review=dict(id='a'*64,proposal=dict(work_date='2026-02-02',manual_hours='3',rate_divisor=9,reason='User-entered reason',predecessor_id=None),extra=2,amount=Decimal('77.777'),expires=datetime.now(UTC))
    # Filter registration is part of the actual router factory.
    from app.overtime_day_routes import overtime_day_router
    overtime_day_router(templates)
    rendered=templates.env.get_template('overtime_day_review.html').render(request=request,item=item,run=run,review=review,awards=[],monthly=None,csrf_token='synthetic',admin='synthetic')
    for language in ('en','zh'):
        out=translate_html(rendered,language)
        assert not re.search('[\u0600-\u06ff]',out),re.findall('[\u0600-\u06ff][^<]*',out)
    review['proposal']['reason']=''
    rendered=templates.env.get_template('overtime_day_review.html').render(request=request,item=item,run=run,review=review,awards=[],monthly=None,csrf_token='synthetic',admin='synthetic')
    for language in ('en','zh'):assert not re.search('[\u0600-\u06ff]',translate_html(rendered,language))



def test_monthly_total_line_keeps_each_label_and_value_separate():
    """The monthly total line is the one place the owner reads two amounts together.

    Each label and its value are two elements: a label sharing a text node with its number reads as one
    sentence, which is the defect the glued-pair sweep exists for. Both languages that translate the line
    keep the sentence translated, because the sentence's own catalog key includes its leading period.
    """
    from app.main import templates
    from app.i18n import translate_html
    from types import SimpleNamespace as NS
    from datetime import date
    from starlette.requests import Request
    from app.overtime_day_routes import overtime_day_router
    request=Request({'type':'http','method':'GET','path':'/','headers':[],'query_string':b'','session':{},'state':{'language':'ar','admin_role':'system_admin'}})
    item=NS(id=1,employee_name_snapshot='Test Employee',employee_code_snapshot='TEST',salary_basis=6000,performance_bonus=1000)
    run=NS(id=1,period_start=date(2026,2,1),period_end=date(2026,2,28),status='draft')
    overtime_day_router(templates)
    monthly=dict(hours=12,amount='1,234.50',digest='d'*64)
    rendered=templates.env.get_template('overtime_day_review.html').render(request=request,item=item,run=run,review=None,awards=[],monthly=monthly,csrf_token='synthetic',admin='synthetic')
    assert rendered.count('class="kv-pair')==2,rendered.count('class="kv-pair')
    assert '<span class="kv-label">الساعات</span><span class="kv-value"><bdi>12</bdi>' in rendered
    assert '<span class="kv-label">المبلغ</span><span class="kv-value"><bdi>1,234.50</bdi>' in rendered
    assert '<span>المبلغ</span> 1,234.50' not in rendered
    for language in ('en','zh'):
        out=translate_html(rendered,language)
        assert not re.search('[\u0600-\u06ff]',out),re.findall('[\u0600-\u06ff][^<]*',out)
        assert out.count('class="kv-pair')==2
        assert '1,234.50' in out

@pytest.mark.parametrize('competitor',['login','daily_post','restore_gate'])
def test_product_get_shared_read_vs_login_post_restore(committed_day,monkeypatch,competitor):
    import threading
    from sqlalchemy import text
    from app.main import app
    from app.config import settings
    from app.security import hash_password
    from app.restore_lock import RESTORE_LOCK_KEY
    import app.overtime_day_routes as routes
    Session,auth,item_id,attendance_id=committed_day
    monkeypatch.setattr(routes,'SessionLocal',Session);monkeypatch.setattr('app.main.SessionLocal',Session)
    def db():
        with Session() as session:yield session
    app.dependency_overrides[get_db]=db
    with Session.begin() as session:session.get(AdminAccount,auth['actor_id']).password_hash=hash_password('Synthetic-Get-Gate-123!')
    body={'admin_username':'synthetic-ot-race','admin_session_version':auth['session_version'],'admin_session_id':auth['session_id'],'_csrf_token':'synthetic-csrf-only'}
    signed=TimestampSigner(settings.session_secret).sign(base64.b64encode(json.dumps(body).encode())).decode()
    entered=threading.Event();release=threading.Event();started=threading.Event();done=threading.Event();errors=[];out={}
    original=routes.authority
    def pause(db,auth,**kwargs):
        result=original(db,auth,**kwargs)
        if kwargs.get('read_only'):
            # Read-only shared gate must coexist with a second reader now.
            with Session.begin() as second:
                second.execute(text("SET LOCAL lock_timeout='1000ms'"))
                second.execute(text('SELECT pg_advisory_xact_lock_shared(:key)'),dict(key=RESTORE_LOCK_KEY))
            entered.set();assert release.wait(8)
        return result
    monkeypatch.setattr(routes,'authority',pause)
    def get():
        try:
            with TestClient(app) as client:
                client.cookies.set('session',signed);out['get']=client.get(f'/payroll/items/{item_id}/overtime-days').status_code
        except Exception as exc:errors.append(exc)
    def competing():
        try:
            started.set()
            if competitor=='restore_gate':
                with Session.begin() as session:
                    session.execute(text('SELECT pg_advisory_xact_lock(:key)'),dict(key=RESTORE_LOCK_KEY));out['other']=200
            else:
                with TestClient(app) as client:
                    client.cookies.set('session',signed)
                    if competitor=='login':result=client.post('/login',data=dict(csrf_token='synthetic-csrf-only',username='synthetic-ot-race',password='Synthetic-Get-Gate-123!'),follow_redirects=False)
                    else:result=client.post(f'/payroll/items/{item_id}/overtime-days/review',data=form(),follow_redirects=False)
                    out['other']=result.status_code
            done.set()
        except Exception as exc:errors.append(exc)
    reader=threading.Thread(target=get);writer=threading.Thread(target=competing)
    try:
        reader.start();assert entered.wait(5)
        writer.start();assert started.wait(3);assert not done.wait(.15)
    finally:
        release.set();reader.join(10)
        if writer.ident is not None:writer.join(10)
        app.dependency_overrides.clear()
    assert not reader.is_alive() and not writer.is_alive() and not errors,errors
    assert out['get']==200
    assert out['other']==(303 if competitor=='login' else 200)


def test_daily_get_must_keep_middleware_gate():
    from app.restore_lock import route_declares_exclusive_gate
    assert not route_declares_exclusive_gate('GET','/payroll/items/1/overtime-days')


def test_the_page_lists_the_days_that_carry_a_surplus(daily_client):
    """720 punched minutes against a 480-minute schedule showed as overtime zero with no indication (defect 6).

    The page was a blank form: the only way to find the day was to know its date already. It now lists every day of
    the month whose saved punch exceeds the saved schedule, counts the days with a zero surplus and the days whose
    evidence is incomplete (unknown, never zero), and offers the day as a prefill without entering any hours.
    """
    from datetime import date, datetime, timedelta

    from app.models import AttendanceDailyRecord, PayrollItem
    client,Session,_auth,item_id=daily_client;url=f'/payroll/items/{item_id}/overtime-days'
    with Session.begin() as db:
        employee_id=db.get(PayrollItem,item_id).employee_id
        for day,worked in ((date(2026,2,3),720),(date(2026,2,4),480)):
            db.add(AttendanceDailyRecord(schedule_source='schedule',employee_id=employee_id,work_date=day,
                status='approved',scheduled_start_at=datetime(2026,2,day.day,9),scheduled_end_at=datetime(2026,2,day.day,17),
                approved_clock_in=datetime(2026,2,day.day,9),approved_clock_out=datetime(2026,2,day.day,9)+timedelta(minutes=worked),
                worked_minutes=worked))
        # A punched day with no schedule at all: the surplus is unknown, and it must never read as zero.
        db.add(AttendanceDailyRecord(schedule_source=None,employee_id=employee_id,work_date=date(2026,2,5),
            status='approved',approved_clock_in=datetime(2026,2,5,9),approved_clock_out=datetime(2026,2,5,17),
            worked_minutes=480))
    page=client.get(url);assert page.status_code==200
    assert 'data-surplus-day-count="2"' in page.text
    assert 'data-surplus-total="6"' in page.text
    assert 'data-zero-surplus-days="1"' in page.text
    assert 'data-unknown-day-count="1"' in page.text
    row=re.search(r'<tr data-surplus-day="2026-02-03">(.*?)</tr>',page.text,re.DOTALL);assert row
    assert '>720<' in row.group(1) and '>480<' in row.group(1) and '>4<' in row.group(1)
    assert 'data-surplus-day="2026-02-02"' in page.text
    assert 'data-unknown-day="2026-02-05"' in page.text and 'shift_not_scheduled' in page.text
    assert 'data-surplus-awarded' not in page.text
    # The link prefills the day only: no hours, no reason, no decision.
    prefilled=client.get(url+'?day=2026-02-03');assert prefilled.status_code==200
    assert 'name="work_date" value="2026-02-03"' in prefilled.text
    assert 'name="manual_hours" inputmode="decimal" maxlength="13" required dir="ltr">' in prefilled.text
    reviewed=client.post(url+'/review',data=form());receipt=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',reviewed.text).group(1)
    client.post(url+'/confirm',data={'csrf_token':'synthetic-csrf-only','receipt_id':receipt,'human_confirmed':'yes'})
    decided=client.get(url)
    assert 'data-surplus-awarded="2026-02-02"' in decided.text


def test_the_review_refusal_reads_in_the_three_languages(daily_client):
    """The employee sees the review refusal in the page's own language, and the Arabic never leaks into en or zh.

    Mutation: change a word in app.refusal_messages._OVERTIME['Explicit review required.'] and the English and Chinese
    cases fail, because the catalogue is keyed by the Arabic sentence and the page then prints the Arabic.
    """
    from app.i18n import translate_text
    from app.refusal_messages import OVERTIME_SENTENCES

    client, _Session, _auth, item_id = daily_client
    arabic = OVERTIME_SENTENCES['review_required']
    for language, expected in (("ar", arabic),
                               ("en", translate_text(arabic, "en")),
                               ("zh", translate_text(arabic, "zh"))):
        client.cookies.set("my_hr_language", language)
        page = client.get(f"/payroll/items/{item_id}/overtime-days", params={"error": "review_required"})
        assert page.status_code == 200, page.status_code
        assert expected in page.text, f"{language}: the review sentence is not on the page"
        if language != "ar":
            assert arabic not in page.text, f"{language}: the Arabic sentence leaked into the {language} page"


def _confirm_two_days(client,item_id):
    """Two approved surplus days of 2 hours each, confirmed through the routes HR uses."""
    url=f'/payroll/items/{item_id}/overtime-days'
    for work_date in ('2026-02-02','2026-02-03'):
        posted=client.post(url+'/review',data=dict(csrf_token='synthetic-csrf-only',work_date=work_date,manual_hours='2',reason='',predecessor_id=''))
        assert posted.status_code==200,posted.text[:400]
        receipt=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',posted.text).group(1)
        confirmed=client.post(url+'/confirm',data=dict(csrf_token='synthetic-csrf-only',receipt_id=receipt,human_confirmed='yes'))
        assert confirmed.status_code==200,confirmed.text[:400]
    return url


def _post_monthly(client,url):
    page=client.get(url)
    digest=re.search(r'name="expected_digest" value="([a-f0-9]{64})"',page.text).group(1)
    return client.post(url+'/monthly',data=dict(csrf_token='synthetic-csrf-only',expected_digest=digest,human_confirmed='yes'),follow_redirects=False)


def test_the_month_rounds_once_on_its_total_not_on_each_day(two_day_client):
    """The approved rule rounds the month's overtime once on its total. Two days of 50.005 each are 100.010, so the
    month pays 100.01; rounding each day first and adding the rounded figures would pay 100.02."""
    client,Session,auth,item_id=two_day_client
    url=_confirm_two_days(client,item_id)
    with Session() as db:
        stored=sorted(Decimal(award.amount_unrounded) for award in db.scalars(select(OvertimeDayAward)).all())
    assert stored==[Decimal('50.005'),Decimal('50.005')]  # the day keeps its exact value
    assert sum((money(day) for day in stored),Decimal('0.00'))==Decimal('100.02')  # what rounding each day would pay
    assert _post_monthly(client,url).status_code==303
    with Session() as db:
        item=db.get(PayrollItem,item_id)
    assert item.overtime_amount==Decimal('100.01') and item.overtime_hours==Decimal('4')


def test_the_month_from_days_equals_the_same_month_entered_as_one_total(two_day_client):
    """Four hours entered as one monthly figure and the same four hours confirmed day by day must pay the same."""
    client,Session,auth,item_id=two_day_client
    url=_confirm_two_days(client,item_id)
    assert _post_monthly(client,url).status_code==303
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        from_days=item.overtime_amount
        run=db.get(PayrollRun,item.payroll_run_id,populate_existing=True)
        # The same month with the same hours entered as a single monthly figure: no daily awards, one rounding.
        item.overtime_daily_digest=None;item.overtime_hours=Decimal('4');item.overtime_approved=True
        recompute_payroll_item(item,run)
        entered_as_one=item.overtime_amount
    assert from_days==entered_as_one==Decimal('100.01')


def test_reviewing_the_month_twice_does_not_double_the_amount(two_day_client):
    client,Session,auth,item_id=two_day_client
    url=_confirm_two_days(client,item_id)
    assert _post_monthly(client,url).status_code==303
    assert _post_monthly(client,url).status_code==303
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        reviews=db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action=='overtime_daily_monthly_reviewed'))
        awards=db.scalar(select(func.count()).select_from(OvertimeDayAward))
    assert item.overtime_amount==Decimal('100.01') and item.overtime_hours==Decimal('4')
    assert reviews==2 and awards==2


def _legacy_day(client,Session,auth,item_id,work_date,rounded):
    """A day confirmed by the code that stored the rounded figure, then read through the same page."""
    import json
    from sqlalchemy import text
    url=f'/payroll/items/{item_id}/overtime-days'
    posted=client.post(url+'/review',data=dict(csrf_token='synthetic-csrf-only',work_date=work_date,manual_hours='2',reason='',predecessor_id=''))
    assert posted.status_code==200,posted.text[:300]
    receipt=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',posted.text).group(1)
    with Session.begin() as db:
        row=db.get(OvertimeDayReviewReceipt,receipt,populate_existing=True)
        p=json.loads(row.proposal_json)
        db.execute(text("INSERT INTO overtime_day_awards(receipt_id,predecessor_id,item_id,work_date,manual_hours,rate_divisor,source_digest,amount_unrounded,confirmed_by,confirmed_at) VALUES (:r,NULL,:i,:d,:h,:v,:z,:a,:c,now())"),
            dict(r=receipt,i=row.item_id,d=row.work_date,h=p['manual_hours'],v=p['rate_divisor'],z=row.source_digest,a=str(rounded),c=auth['actor_id']))
    return url


def test_a_month_of_days_confirmed_before_the_fix_pays_the_one_rounding_figure(two_day_client):
    """Both days hold the rounded figure an older row stored (50.01 each). Their own inputs give 50.005 each, so the
    month is 100.010 rounded once = 100.01, not the 100.02 the two stored figures add up to."""
    client,Session,auth,item_id=two_day_client
    url=_legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    with Session() as db:
        stored=[Decimal(a.amount_unrounded) for a in db.scalars(select(OvertimeDayAward)).all()]
    assert sorted(stored)==[Decimal('50.01'),Decimal('50.01')] and sum(stored,Decimal('0'))==Decimal('100.02')
    assert _post_monthly(client,url).status_code==303
    with Session() as db:
        item=db.get(PayrollItem,item_id)
    assert item.overtime_amount==Decimal('100.01') and item.overtime_hours==Decimal('4')


def test_a_mixed_month_of_old_and_new_days_pays_the_one_rounding_figure(two_day_client):
    client,Session,auth,item_id=two_day_client
    url=_legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    posted=client.post(url+'/review',data=dict(csrf_token='synthetic-csrf-only',work_date='2026-02-03',manual_hours='2',reason='',predecessor_id=''))
    receipt=re.search(r'name="receipt_id" value="([a-f0-9]{64})"',posted.text).group(1)
    assert client.post(url+'/confirm',data=dict(csrf_token='synthetic-csrf-only',receipt_id=receipt,human_confirmed='yes')).status_code==200
    assert _post_monthly(client,url).status_code==303
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        stored=sorted(Decimal(a.amount_unrounded) for a in db.scalars(select(OvertimeDayAward)).all())
    assert stored==[Decimal('50.005'),Decimal('50.01')]  # one exact row, one rounded row
    assert item.overtime_amount==Decimal('100.01') and item.overtime_hours==Decimal('4')


def test_a_closed_month_with_old_days_keeps_its_proof_after_a_later_salary_change(two_day_client):
    """The month is closed after the fix, read back, and then a live input changes. A run that was correct when it was
    closed must not look tampered with, so the frozen proof may not depend on live salary or attendance."""
    from app.overtime_day_award import verify_frozen_monthly_snapshot
    client,Session,auth,item_id=two_day_client
    url=_legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    assert _post_monthly(client,url).status_code==303
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        run=db.get(PayrollRun,item.payroll_run_id,populate_existing=True)
        run.status='closed'
    with Session() as db:  # read it back as a closed month
        item=db.get(PayrollItem,item_id)
        assert item.overtime_amount==Decimal('100.01')
        verify_frozen_monthly_snapshot(db,item)
    with Session.begin() as db:  # an unrelated live change after the close
        item=db.get(PayrollItem,item_id,populate_existing=True)
        item.salary_basis=Decimal('6000.00')
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        verify_frozen_monthly_snapshot(db,item)  # still the figure it was closed with


def test_a_recorded_figure_the_rows_do_not_produce_still_fails_the_frozen_proof(two_day_client):
    """A recorded figure that neither the stored rows nor the posting produces is tampering with the evidence itself,
    not a live source change, and must still refuse."""
    from sqlalchemy import text
    from app.overtime_day_award import verify_frozen_monthly_snapshot
    client,Session,auth,item_id=two_day_client
    url=_legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    assert _post_monthly(client,url).status_code==303
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        db.get(PayrollRun,item.payroll_run_id,populate_existing=True).status='closed'
    with Session.begin() as db:
        db.get(PayrollItem,item_id,populate_existing=True).overtime_amount=Decimal('99.99')  # neither the stored rows (100.02) nor the posting (100.01) produce it
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        with pytest.raises(ValueError,match='proof mismatch'):verify_frozen_monthly_snapshot(db,item)


def test_the_old_row_sum_cannot_stand_in_for_a_month_posted_with_day_values(two_day_client):
    """The month was posted from the day values (100.01). Swapping the recorded figure for the sum of the old rounded
    rows (100.02) must not pass on the older compatibility reading."""
    from app.overtime_day_award import verify_frozen_monthly_snapshot
    client,Session,auth,item_id=two_day_client
    url=_legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    assert _post_monthly(client,url).status_code==303
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        db.get(PayrollRun,item.payroll_run_id,populate_existing=True).status='closed'
        assert item.overtime_amount==Decimal('100.01')
        item.overtime_amount=Decimal('100.02')  # exactly the sum of the two old rounded rows
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        with pytest.raises(ValueError,match='proof mismatch'):verify_frozen_monthly_snapshot(db,item)


def test_a_month_closed_before_the_day_values_were_recorded_still_verifies_on_its_own_rows(two_day_client):
    """A historical month: no posting carries day values, its figure is the sum of what its rows stored (100.02)."""
    from sqlalchemy import text
    from app.overtime_day_award import verify_frozen_monthly_snapshot, verified_day_totals
    client,Session,auth,item_id=two_day_client
    _legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        db.get(PayrollRun,item.payroll_run_id,populate_existing=True).status='closed'
        hours,_amount,digest=verified_day_totals(db,item.id)
        # the shape the code that closed it left behind: the stored rows' own sum, and no recorded day values
        item.overtime_daily_digest=digest;item.overtime_daily_hours=str(hours);item.overtime_hours=hours
        item.overtime_amount=Decimal('100.02')
        db.execute(text("DELETE FROM audit_logs WHERE action='overtime_daily_monthly_reviewed'"))
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        verify_frozen_monthly_snapshot(db,item)


def test_an_incomplete_recent_posting_refuses_instead_of_falling_back(two_day_client):
    """A posting exists and states the day-value figure, but carries no day values. The older row-sum reading may not
    take over: an incomplete record of a month posted from day values is refused."""
    from sqlalchemy import text
    from app.overtime_day_award import DAILY_VALUES_PROOF,verify_frozen_monthly_snapshot, verified_day_totals
    client,Session,auth,item_id=two_day_client
    _legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        db.get(PayrollRun,item.payroll_run_id,populate_existing=True).status='closed'
        hours,_amount,digest=verified_day_totals(db,item.id)
        item.overtime_daily_digest=digest;item.overtime_daily_hours=str(hours);item.overtime_hours=hours
        item.overtime_amount=Decimal('100.02')  # swapped to the sum of the old rounded rows
        import json as _json
        db.execute(text("INSERT INTO audit_logs(actor,action,entity_type,entity_id,new_value,reason,created_at) VALUES ('synthetic','overtime_daily_monthly_reviewed','payroll_item',:e,:v,'synthetic',now())"),
            dict(e=str(item.id),v=_json.dumps(dict(proof=DAILY_VALUES_PROOF,digest=digest,hours=str(hours),amount='100.01'),sort_keys=True,separators=(',',':'))))
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        with pytest.raises(ValueError,match='proof mismatch'):verify_frozen_monthly_snapshot(db,item)


def test_a_historical_month_with_its_own_posting_still_verifies(two_day_client):
    """The pre-change shape: a posting that states the sum of the stored rows and no day values. It still verifies."""
    from sqlalchemy import text
    from app.overtime_day_award import verify_frozen_monthly_snapshot, verified_day_totals
    client,Session,auth,item_id=two_day_client
    _legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        db.get(PayrollRun,item.payroll_run_id,populate_existing=True).status='closed'
        hours,_amount,digest=verified_day_totals(db,item.id)
        item.overtime_daily_digest=digest;item.overtime_daily_hours=str(hours);item.overtime_hours=hours
        item.overtime_amount=Decimal('100.02')  # the figure the older code closed it with
        import json as _json
        db.execute(text("INSERT INTO audit_logs(actor,action,entity_type,entity_id,new_value,reason,created_at) VALUES ('synthetic','overtime_daily_monthly_reviewed','payroll_item',:e,:v,'synthetic',now())"),
            dict(e=str(item.id),v=_json.dumps(dict(digest=digest,hours=str(hours),amount='100.02'),sort_keys=True,separators=(',',':'))))
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        verify_frozen_monthly_snapshot(db,item)


def test_a_newer_unmarked_posting_cannot_push_a_modern_month_back_to_compatibility(two_day_client):
    """The month was posted with the day values (marked). A later record without the marker, stating the old row sum,
    must not be read as a historical posting: the marked record decides."""
    from sqlalchemy import text
    from app.overtime_day_award import DAILY_VALUES_PROOF,verify_frozen_monthly_snapshot,verified_day_totals
    client,Session,auth,item_id=two_day_client
    url=_legacy_day(client,Session,auth,item_id,'2026-02-02',Decimal('50.01'))
    _legacy_day(client,Session,auth,item_id,'2026-02-03',Decimal('50.01'))
    assert _post_monthly(client,url).status_code==303
    with Session.begin() as db:
        item=db.get(PayrollItem,item_id,populate_existing=True)
        db.get(PayrollRun,item.payroll_run_id,populate_existing=True).status='closed'
        hours,_amount,digest=verified_day_totals(db,item.id)
        import json as _json
        db.execute(text("INSERT INTO audit_logs(actor,action,entity_type,entity_id,new_value,reason,created_at) VALUES ('synthetic','overtime_daily_monthly_reviewed','payroll_item',:e,:v,'synthetic',now())"),
            dict(e=str(item.id),v=_json.dumps(dict(digest=digest,hours=str(hours),amount='100.02'),sort_keys=True,separators=(',',':'))))
        item.overtime_amount=Decimal('100.02')
    with Session() as db:
        item=db.get(PayrollItem,item_id)
        with pytest.raises(ValueError,match='proof mismatch'):verify_frozen_monthly_snapshot(db,item)

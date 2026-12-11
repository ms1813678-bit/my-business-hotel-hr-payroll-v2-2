# ruff: noqa: F811
"""New allowance integration against freshly migrated disposable PostgreSQL."""
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.allowance_catalog import KINDS, total
from app.models import AdminAccount, AuditLog, PayrollItem
from app.payroll_simulation import _transient_copy
from app.report_builder import _item_earnings
from app.print_amounts import printed_pounds
from app.salary_certificate import certificate_source
from app.salary_words import currency_words, currency_words_en
from tests.test_g4_payroll_real_pg_flow import pgapp, _csrf, _login  # noqa: F401


@pytest.fixture(autouse=True)
def route_factories(pgapp, monkeypatch):
    monkeypatch.setattr('app.allowance_routes.SessionLocal', pgapp.factory)
    monkeypatch.setattr('app.salary_certificate_routes.SessionLocal', pgapp.factory)

def create(c):
    _login(c)
    tok = _csrf(c.get('/payroll'))
    r = c.post('/payroll', data={'csrf_token': tok, 'year':'2026','month':'10'}, follow_redirects=False)
    assert r.status_code == 303 and 'error' not in r.headers['location']
    with c.factory() as db:
        item = db.scalar(select(PayrollItem))
        return tok, item.id, item.payroll_run_id


def payload(tok, **overrides):
    values = {k:'0.00' for k in KINDS}
    values.update(csrf_token=tok, other_note='', housing='1500.25', transport='500.50')
    values.update(overrides)
    return values


def test_an_allowance_that_passes_the_money_column_ceiling_is_refused_before_it_is_written(pgapp):
    """LIM-1: a line accepts ten digits, but the month's total can pass what a Numeric(12,2) column holds. It used to
    reach the insert and come back as a database failure the clerk could not act on. Now it is refused with its own
    code, nothing is stored, and the page says what to review."""
    c=pgapp; tok,item_id,run_id=create(c)
    with c.factory() as db:
        before=total(db.get(PayrollItem,item_id))
    r=c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok,housing='9999999999.99'),follow_redirects=False)
    assert r.status_code==303 and r.headers['location']==f'/payroll/items/{item_id}/allowances?error=allowance_ceiling', r.headers
    with c.factory() as db:
        assert total(db.get(PayrollItem,item_id))==before
    page=c.get(f'/payroll/items/{item_id}/allowances?error=allowance_ceiling')
    assert "أكبر من أقصى مبلغ" in page.text


def test_allowances_add_once_and_survive_simulation_reports_approval_close(pgapp):
    c=pgapp; tok,item_id,run_id=create(c)
    with c.factory() as db:
        before=db.get(PayrollItem,item_id)
        original=before.net_pay
        ot=before.overtime_amount
    for _ in range(2):
        r=c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok),follow_redirects=False)
        assert r.headers['location']==f'/payroll/runs/{run_id}', r.headers
    with c.factory() as db:
        item=db.get(PayrollItem,item_id)
        delta=D('1500.25')+D('500.50')
        assert total(item)==delta
        # The stored net is a whole pound (Mo, 8 Dec 2026).
        assert item.net_pay==printed_pounds(original+delta)
        assert item.overtime_amount==ot
        assert total(_transient_copy(item))==delta
        assert _item_earnings(item)==sum((item.base_salary,item.attendance_bonus,item.performance_bonus,
            item.occupancy_bonus,item.other_bonus,item.staff_reward_amount,item.leave_cash_amount,item.overtime_amount))+delta
        assert len(list(db.scalars(select(AuditLog).where(AuditLog.action=='payroll_allowances_updated'))))==1
    for step in ('approve','close'):
        r=c.post(f'/payroll/runs/{run_id}/{step}',data={'csrf_token':tok},follow_redirects=False)
        assert r.status_code==303 and 'error' not in r.headers['location']
    r=c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok,housing='9999'),follow_redirects=False)
    assert 'error=allowance_locked' in r.headers['location']
    with c.factory() as db:
        item=db.get(PayrollItem,item_id)
        assert total(item)==delta and item.net_pay==printed_pounds(original+delta)
        source,values=certificate_source(db,item.employee_id)
        # Mo, 5 Dec 2026 (applied to the certificate on 6 Dec, item 2): the certificate prints whole pounds, so
        # the value it carries is the rounded figure and its words say that same figure. The recorded source
        # keeps the exact salary it was issued from.
        assert D(values['salary'])==printed_pounds(item.salary_basis+delta)
        assert D(source['total'])==item.salary_basis+delta
        # The basic is read from the salary history as of the first day of the issued month; the allowances still
        # come from the month that recorded them. It pinned the payroll month as the whole source (CERT-1); with the
        # pre-CERT-1 source restored, the month named is the issued month and the money still comes from the closed
        # month's rows.
        assert source['month']=='2026-12-01' and source['salary_source']=='salary_history'
        assert source['allowances_source'].startswith('PayrollItemAllowance 2026-10')
    with pytest.raises(DBAPIError):
        with c.factory.begin() as db:
            db.execute(text('UPDATE payroll_item_allowances SET amount=9999 WHERE payroll_item_id=:i'),{'i':item_id})


@pytest.mark.parametrize('bad', ['-1','NaN','Infinity','1e3','1.001','10000000000.00',''])
def test_invalid_amount_rolls_back_everything(pgapp,bad):
    c=pgapp;tok,item_id,_=create(c)
    r=c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok,housing=bad),follow_redirects=False)
    assert 'error=allowance_amount' in r.headers['location']
    with c.factory() as db:
        assert not db.get(PayrollItem,item_id).allowances
        assert not list(db.scalars(select(AuditLog).where(AuditLog.action=='payroll_allowances_updated')))


def test_other_requires_name_and_finance_writes_like_hr(pgapp):
    """Item 25: finance has the HR write set, so allowances and certificates are open to finance."""
    c=pgapp;tok,item_id,_=create(c)
    r=c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok,other='20'),follow_redirects=False)
    assert 'error=allowance_other_name' in r.headers['location']
    with c.factory.begin() as db:
        admin=db.scalar(select(AdminAccount));admin.role='finance'
    assert c.get(f'/payroll/items/{item_id}/allowances').status_code==200
    assert c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok),follow_redirects=False).status_code!=403
    assert c.get('/forms/salary-certificate').status_code==200


def test_a_draft_month_is_not_where_the_basic_comes_from(pgapp):
    """It pinned CERT-1: with only a draft month the certificate refused outright, and after closing the month the
    whole figure came from that month. With the pre-CERT-1 source restored, a draft month is never the basic - the
    salary history is - and closing the month changes nothing about where the basic came from; the month's recorded
    allowances are still the allowances."""
    from app.models import PayrollRun
    c=pgapp;_,item_id,run_id=create(c)
    with c.factory() as db:
        employee_id=db.get(PayrollItem,item_id).employee_id
        source,values=certificate_source(db,employee_id)
        assert source['salary_source']=='salary_history'
        assert source['basic_field']=='Employee.basic_salary'
        assert source['month']=='2026-12-01'
        draft_basic, draft_total = D(source['basic']), D(source['total'])
        assert draft_total==D(source['basic'])+D(source['allowances'])
        assert D(values['salary'])==printed_pounds(draft_total)
    assert c.get(f'/forms/salary-certificate?employee_id={employee_id}').status_code==200
    with c.factory.begin() as db:
        db.get(PayrollRun,run_id).status='closed'
    with c.factory() as db:
        closed,_=certificate_source(db,employee_id)
        assert closed['salary_source']=='salary_history' and D(closed['basic'])==draft_basic
    with c.factory() as db:
        assert not list(db.scalars(select(AuditLog).where(AuditLog.action=='salary_certificate_issued')))


def test_certificate_refuses_when_neither_the_file_nor_a_closed_month_has_a_salary(pgapp):
    from app.models import Employee, PayrollRun
    c=pgapp;_,item_id,run_id=create(c)
    with c.factory.begin() as db:
        item=db.get(PayrollItem,item_id)
        db.get(Employee,item.employee_id).basic_salary=D('0')
        item.salary_basis=D('0')
        db.get(PayrollRun,run_id).status='draft'
    with c.factory() as db:
        employee_id=db.get(PayrollItem,item_id).employee_id
        # It pinned the CERT-1 sentence ("no closed or approved month"). With the pre-CERT-1 source restored the
        # refusal names the two places it looked: the employee file and a closed month.
        with pytest.raises(ValueError,match='لا يوجد راتب مسجل في ملف الموظف'):
            certificate_source(db,employee_id)
    r=c.get(f'/forms/salary-certificate?employee_id={employee_id}')
    assert r.status_code==200 and 'لا يوجد راتب مسجل في ملف الموظف' in r.text
    with c.factory() as db:
        assert not list(db.scalars(select(AuditLog).where(AuditLog.action=='salary_certificate_issued')))


def test_a_closed_month_is_read_when_the_file_has_no_salary(pgapp):
    """A delegated decision of 10 Dec 2026: the certificate reads the closed month and falls back to the employee file
    instead of refusing. With nothing on the file, the closed month's own salary basis is what it prints."""
    from app.models import Employee, PayrollRun
    c=pgapp;_,item_id,run_id=create(c)
    with c.factory.begin() as db:
        item=db.get(PayrollItem,item_id)
        db.get(Employee,item.employee_id).basic_salary=D('0')
        db.get(PayrollRun,run_id).status='closed'
    with c.factory() as db:
        employee_id=db.get(PayrollItem,item_id).employee_id
        run_month=db.get(PayrollRun,run_id).period_start.isoformat()
        source,_values=certificate_source(db,employee_id)
    assert source['salary_source']=='last_closed_month'
    assert source['basic_field']=='PayrollItem.salary_basis'
    assert source['month']==run_month
    assert D(source['basic'])==D('6000.00')


def test_the_certificate_prints_the_salary_in_force_on_the_first_of_the_issued_month(pgapp):
    """It pinned CERT-1: the basic came from the last closed month, so a raise recorded after it did not reach the
    certificate. With the pre-CERT-1 source restored the basic is the employee file's salary as of the first day of
    the issued month - and a raise written straight onto the file with no history entry is that salary, so it prints.
    The allowances still come from the closed month's own rows."""
    from app.models import Employee, PayrollRun
    c=pgapp;tok,item_id,run_id=create(c)
    r=c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok,housing='1000'),follow_redirects=False)
    assert 'error' not in r.headers['location']
    with c.factory.begin() as db:
        item=db.get(PayrollItem,item_id)
        db.refresh(item,['allowances'])
        db.get(PayrollRun,run_id).status='closed'
        employee_id=item.employee_id
        closed_basic=D(item.salary_basis)
        closed_allowances=total(item)
        closed_total=closed_basic+closed_allowances
        db.get(Employee,employee_id).basic_salary=closed_basic+D('2000')
    with c.factory() as db:
        source,values=certificate_source(db,employee_id)
        assert source['salary_source']=='salary_history'
        assert D(source['basic'])==closed_basic+D('2000'), "the file's salary is the one in force"
        assert D(source['total'])==closed_basic+D('2000')+closed_allowances
        assert D(values['salary'])==printed_pounds(D(source['total']))
        assert source['allowances_source'].startswith('PayrollItemAllowance 2026-10')
        # The file is the first place the basic comes from, so zeroing it falls back to the last closed month and
        # only the basic moves: the allowances are unchanged.
        db.get(Employee,employee_id).basic_salary=D('0')
        db.flush()
        again,_=certificate_source(db,employee_id)
        assert again['salary_source']=='last_closed_month'
        assert D(again['basic'])==closed_basic
        assert D(again['allowances'])==D(source['allowances'])


def test_currency_words_exact_sample_and_fractional_suggestion():
    ar,zh=currency_words(D('15000'))
    assert ar=='خمسة عشر ألف جنيه لا غير'
    assert zh=='壹万伍仟埃及镑整'
    assert currency_words(D('10001.25'))[1]=='壹万零壹埃及镑贰拾伍皮阿斯特'
    for value in ('NaN','-1','1.001'):
        with pytest.raises(ValueError): currency_words(value)


def test_certificate_issue_audits_print_docx_and_refuses_stale_source(pgapp):
    from app.salary_certificate_text import FIELDS
    from zipfile import ZipFile
    from io import BytesIO
    c=pgapp;tok,item_id,run_id=create(c)
    from app.models import Employee
    with c.factory.begin() as db:
        item=db.get(PayrollItem,item_id)
        employee=db.get(Employee,item.employee_id);employee.national_id='00000000000000'
        employee_id=employee.id
    for step in ('approve','close'):
        r=c.post(f'/payroll/runs/{run_id}/{step}',data={'csrf_token':tok},follow_redirects=False)
        assert r.status_code==303 and 'error' not in r.headers['location']
    with c.factory() as db:
        source,values=certificate_source(db,employee_id)
    values.update(latin_name='Synthetic Employee',bank_ar='بنك تجريبي',bank_zh='示例银行')
    data={k:values[k] for k in FIELDS}
    data.update(csrf_token=tok,employee_id=str(employee_id),digest=source['digest'],confirmed='yes',output='print')
    # GET review is read-only, POST requires the explicit checkbox and CSRF.
    assert c.post('/forms/salary-certificate/issue',data={**data,'confirmed':''}).status_code==400
    assert c.post('/forms/salary-certificate/issue',data={**data,'csrf_token':'bad'}).status_code==403
    r=c.post('/forms/salary-certificate/issue',data=data)
    # Mo, 5 Dec 2026 (applied to the certificate on 6 Dec, item 2): printed money carries no piastres.
    assert r.status_code==200 and '工资证明' in r.text and '6,000' in r.text and '6,000.00' not in r.text
    assert '示例银行' in r.text and 'بنك تجريبي' in r.text
    # Letterhead (Mo, 30 Nov 2026 00:04: hotel name and logo only) and the Arabic sheet is Arabic+Chinese only.
    assert 'M.Y. Business Hotel' in r.text and '/static/hotel-logo-transparent.png' in r.text
    # The Chinese block carries the generated Latin spelling, and the stored name in brackets beside it when that name
    # is Latin too (11 Dec 2026): this record stores "PG Employee" and HR typed "Synthetic Employee", so both print and
    # whoever prints the certificate can compare them. A stored name that carries Arabic is dropped from the Chinese
    # block - the Arabic block on the same sheet carries it, which the paragraph assertion below measures. The English
    # sheet is still not printed.
    assert 'Synthetic Employee (PG Employee)' in r.text
    assert 'This is to certify' not in r.text
    # The interface language picks the toolbar word and the sheet, never the direction of an Arabic sheet
    # (5 Dec 2026 19:10). The blank route renders the same sheet and records no issue.
    assert '<html lang="ar" dir="rtl" data-no-translate data-fixed-direction>' in r.text and '>طباعة</button>' in r.text
    c.get('/language/en', headers={'referer': 'http://testserver/forms'}, follow_redirects=False)
    blank_en = c.get('/forms/salary-certificate/blank').text
    assert '<html lang="en" dir="ltr" data-no-translate data-fixed-direction>' in blank_en
    assert '>Print</button>' in blank_en and '工资证明' not in blank_en
    c.get('/language/zh', headers={'referer': 'http://testserver/forms'}, follow_redirects=False)
    blank_zh = c.get('/forms/salary-certificate/blank').text
    assert '<html lang="ar" dir="rtl" data-no-translate data-fixed-direction>' in blank_zh
    assert '>打印</button>' in blank_zh and '工资证明' in blank_zh
    c.get('/language/ar', headers={'referer': 'http://testserver/forms'}, follow_redirects=False)
    r=c.post('/forms/salary-certificate/issue',data={**data,'output':'docx'})
    assert r.status_code==200
    with ZipFile(BytesIO(r.content)) as z:
        xml=z.read('word/document.xml').decode()
        assert '示例银行' in xml and 'w:w="11906"' in xml
        assert 'M.Y. Business Hotel' in xml and 'name="HotelLogo"' in xml
        assert 'word/media/logo.png' in z.namelist()
        assert z.read('word/media/logo.png') == (Path(__file__).resolve().parents[1]/'app'/'static'/'hotel-logo-transparent.png').read_bytes()
        # The Arabic certificate carries Arabic+Chinese, not the English block, and the Chinese block holds the stored
        # Latin name in brackets beside the generated one.
        assert 'Synthetic Employee (PG Employee)' in xml and 'This is to certify' not in xml
    with c.factory() as db:
        # Scoped to this employee: the file shares one database, and a certificate issued by an earlier test is not
        # this test's row (the two reverted pins now issue, which is what made this count read three).
        issues=list(db.scalars(select(AuditLog).where(AuditLog.action=='salary_certificate_issued',
                                                     AuditLog.entity_id==str(employee_id))))
        assert len(issues)==2
    assert c.post('/forms/salary-certificate/issue',data={**data,'digest':'0'*64}).status_code==400
    # CERT-H on the route itself, not only in the validator (reviewer, 9 Dec 2026): a POST that never went through the
    # form's max attribute carried a two-million salary and came back 200 with the figure printed on the sheet.
    # CERT-2: the sheet prints the month's own total, so a number typed into a request that never
    # went through the form is refused for not being that total. The approved ceiling is a basic-salary limit and is
    # checked on the basic the certificate reads, not on this total.
    over=c.post('/forms/salary-certificate/issue',data={**data,'salary':'2000000'},follow_redirects=False)
    # It pinned the refusal (a number that is not the month's own total refused before anything prints). That refusal
    # credited a decision no message or recorded item supports, so it is reverted and the sheet prints the figure the
    # clerk typed, as it did at e7d08ac; the open question is in docs/OPEN_ITEMS.md.
    assert over.status_code==200
    with c.factory() as db:
        # Three: the print issue, the docx issue, and this one. It used to be refused for not being the month's own
        # total; that refusal is reverted (docs/OPEN_ITEMS.md) and the sheet prints the typed figure, so the third
        # issue is recorded like any other.
        assert len(list(db.scalars(select(AuditLog).where(AuditLog.action=='salary_certificate_issued'))))==3
    # English UI: the certificate is English only, same letterhead (the payslip rule, 1 Dec 2026 01:13).
    c.get('/language/en', headers={'referer': 'http://testserver/forms'}, follow_redirects=False)
    r=c.post('/forms/salary-certificate/issue',data=data)
    assert r.status_code==200 and 'Salary Certificate' in r.text and 'Synthetic Employee' in r.text
    assert 'M.Y. Business Hotel' in r.text and 'General Manager' in r.text
    assert 'بنك تجريبي' not in r.text and '示例银行' not in r.text and 'مفردات الراتب' not in r.text
    r=c.post('/forms/salary-certificate/issue',data={**data,'output':'docx'})
    assert r.status_code==200
    with ZipFile(BytesIO(r.content)) as z:
        xml=z.read('word/document.xml').decode()
        assert 'Synthetic Employee' in xml and 'Salary Certificate' in xml and 'M.Y. Business Hotel' in xml
        assert 'بنك تجريبي' not in xml and '示例银行' not in xml
    with c.factory() as db:
        # Five, not four: it used to pin 4 because the typed-figure issue above was still refused when this line was
        # written. That refusal is reverted (docs/OPEN_ITEMS.md) and the issue records like any other, so the five are
        # the print issue, the docx issue, the typed-figure issue, the English print and the English docx
        # (10 Dec 2026 - the count at the earlier assertion was moved to 3 in the same revert, this one was missed).
        assert len(list(db.scalars(select(AuditLog).where(AuditLog.action=='salary_certificate_issued',
                                                          AuditLog.entity_id==str(employee_id)))))==5
    c.get('/language/ar', headers={'referer': 'http://testserver/forms'}, follow_redirects=False)


def test_database_constraints_downgrade_and_delete_audit(pgapp):
    from app.models import PayrollPayment, PayrollRun
    from importlib.util import spec_from_file_location,module_from_spec
    from pathlib import Path
    from unittest.mock import patch
    from datetime import datetime,timezone
    c=pgapp;tok,item_id,run_id=create(c)
    assert 'error' not in c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok),follow_redirects=False).headers['location']
    for sql in (
        "UPDATE payroll_item_allowances SET amount=-1 WHERE payroll_item_id=:i",
        "UPDATE payroll_item_allowances SET kind='family' WHERE payroll_item_id=:i",
        "UPDATE payroll_item_allowances SET kind='other',note='' WHERE kind='housing' AND payroll_item_id=:i",
    ):
        with pytest.raises(DBAPIError):
            with c.factory.begin() as db: db.execute(text(sql),{'i':item_id})
    spec=spec_from_file_location('allowance_migration',Path(__file__).resolve().parents[1]/'alembic/versions/0102_payroll_allowances.py')
    migration=module_from_spec(spec);spec.loader.exec_module(migration)
    with c.factory() as db:
        with patch.object(migration.op,'get_bind',return_value=db.connection()):
            with pytest.raises(RuntimeError,match='Refusing downgrade'):migration.downgrade()
    zeros=payload(tok,**{k:'0.00' for k in KINDS})
    assert 'error' not in c.post(f'/payroll/items/{item_id}/allowances',data=zeros,follow_redirects=False).headers['location']
    with c.factory() as db:
        assert total(db.get(PayrollItem,item_id))==0
        assert len(list(db.scalars(select(AuditLog).where(AuditLog.action=='payroll_allowances_updated'))))==2
    # Payment existence, not paid totals or its status, freezes an item.
    with c.factory.begin() as db:
        db.add(PayrollPayment(payroll_item_id=item_id,amount=D('1'),paid_at=datetime.now(timezone.utc),method='cash',created_by='synthetic'))
    assert 'error' in c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok),follow_redirects=False).headers['location']
    with c.factory() as db:
        assert db.get(PayrollRun,run_id).status=='draft'
        assert not db.get(PayrollItem,item_id).allowances


@pytest.mark.parametrize('amount,expected', [
    ('1', 'جنيه واحد لا غير'),
    ('2', 'جنيهان لا غير'),
    ('3', 'ثلاثة جنيهات لا غير'),
    ('10', 'عشرة جنيهات لا غير'),
    ('11', 'أحد عشر جنيهًا لا غير'),
    ('45', 'خمسة وأربعون جنيهًا لا غير'),
    ('100', 'مائة جنيه لا غير'),
    ('200', 'مائتا جنيه لا غير'),
    ('1000', 'ألف جنيه لا غير'),
    ('2000', 'ألفا جنيه لا غير'),
    ('15000', 'خمسة عشر ألف جنيه لا غير'),
    ('12345', 'اثنا عشر ألف وثلاثمائة وخمسة وأربعون جنيهًا لا غير'),
    ('2000000', 'مليونا جنيه لا غير'),
    # a dual takes the construct form only when the thing it counts comes right after it (review of 9 Dec 2026)
    ('1200', 'ألف ومائتا جنيه لا غير'),
    ('200000', 'مائتا ألف جنيه لا غير'),
    ('1200000', 'مليون ومائتا ألف جنيه لا غير'),
    # a dual followed by another numeral keeps its -ان: nothing after it is annexed to it
    ('2050', 'ألفان وخمسون جنيهًا لا غير'),
    ('2100', 'ألفان ومائة جنيه لا غير'),
    ('2200', 'ألفان ومائتا جنيه لا غير'),
    ('2500', 'ألفان وخمسمائة جنيه لا غير'),
    ('2000500', 'مليونان وخمسمائة جنيه لا غير'),
    # a number whose last two digits are 01 is one number: 10 Dec 2026, the head-plus-one-pound-tail shape read as a
    # legal clause while 6,391 printed «وواحد وتسعون جنيهًا», so 101, 201 and 1,001 join like every other number.
    ('101', 'مائة وواحد جنيهًا لا غير'),
    ('201', 'مائتان وواحد جنيهًا لا غير'),
    # a two-pound tail is its own counted amount: the head has no noun annexed to it, so it keeps its -ان ending
    # (10 Dec 2026: «مائتا وجنيهان» printed a numeral in a form that needs a noun after it, and the words
    # beside a correct figure named a different amount)
    ('202', 'مائتان وجنيهان لا غير'),
    ('102', 'مائة وجنيهان لا غير'),
    ('1001', 'ألف وواحد جنيهًا لا غير'),
])
def test_arabic_currency_words_follow_the_counted_noun(amount, expected):
    """Mo, 8 Dec 2026: the words a bank reads must agree with the number they describe.

    One pound is «جنيه واحد», two are «جنيهان», three to ten take the plural «جنيهات», eleven and above the singular
    «جنيهًا», and a round hundred, thousand or million takes the construct numeral with a singular noun.
    """
    assert currency_words(D(amount))[0] == expected


@pytest.mark.parametrize('amount,expected', [
    ('1', 'One Egyptian Pound'),
    ('2', 'Two Egyptian Pounds'),
    ('15000', 'Fifteen Thousand Egyptian Pounds'),
    ('0.01', 'Zero Egyptian Pounds and One Piastre'),
    ('0.02', 'Zero Egyptian Pounds and Two Piastres'),
    ('5001', 'Five Thousand and One Egyptian Pounds'),
])
def test_english_currency_words_agree_in_number(amount, expected):
    """One pound is a pound and one piastre is a piastre: the words follow the figure (review of 8 Dec 2026)."""
    assert currency_words_en(D(amount)) == expected


def test_certificate_english_words_describe_the_printed_figure():
    """Review of 8 Dec 2026, CERT-2: 5,000.50 printed 5,001 beside words that said "and Fifty Piastres"."""
    from app.salary_certificate_text import paragraphs
    values = dict(employee_name='موظف تجريبي', national_id='29001011234567', start_date='2020-01-01',
                  date='2026-12-08', salary='5000.50', salary_words_ar='نص مؤقت', salary_words_zh='占位',
                  latin_name='Synthetic Employee', bank_ar='بنك تجريبي', bank_zh='测试银行')
    ar, zh, en = paragraphs(values)
    english = en[2]
    assert '5,001' in english
    assert 'Piastre' not in english
    # 9 Dec 2026: a remainder under a hundred is joined with 'and' - "Five Thousand and One". 11 Dec 2026: the words
    # name the currency and the sentence around them does not, so it reads once - «5,001 (Five Thousand and One
    # Egyptian Pounds)» - and never twice in the same line.
    assert '5,001 (Five Thousand and One Egyptian Pounds)' in english
    assert english.count('Egyptian Pounds') == 1, english
    # The Arabic words already followed the printed figure and still do. 9 Dec 2026: on the certificate the
    # parenthesis names no currency at all (CERT-F). 10 Dec 2026: 5,001 is one number, so it reads «خمسة آلاف وواحد»
    # instead of the head plus a one-pound tail.
    assert any('خمسة آلاف وواحد' in line for line in ar)


def test_the_certificate_form_compares_the_amounts_it_prints():
    """Review of 8 Dec 2026, CERT-4: a typed 8,001 beside a computed 8,000.75 warned on first open.

    The page prints whole pounds, so the comparison is between the printed figures.
    """
    from pathlib import Path
    script = (Path(__file__).resolve().parents[1] / 'app' / 'templates' / 'salary_certificate.html').read_text(encoding='utf-8')
    assert 'Math.round(typed)!==Math.round(computed)' in script


def test_currency_zero_groups_do_not_duplicate_zero():
    assert currency_words('100000001')[1]=='壹亿零壹埃及镑整'
    assert currency_words('100010001')[1]=='壹亿零壹万零壹埃及镑整'


def test_certificate_monthly_basis_and_latest_closed_not_latest_draft(pgapp):
    from app.models import PayrollRun
    from datetime import date
    c=pgapp;_,item_id,run_id=create(c)
    with c.factory.begin() as db:
        item=db.get(PayrollItem,item_id)
        item.base_salary=D('123.45')  # partial-month pay is not monthly salary
        run=db.get(PayrollRun,run_id);run.status='closed'
        employee_id=item.employee_id
        db.add(PayrollRun(period_start=date(2026,11,1),period_end=date(2026,11,30),pay_date=date(2026,12,5),status='draft',created_by='synthetic'))
    with c.factory() as db:
        source,values=certificate_source(db,employee_id)
        # It pinned CERT-1: the closed month was the source for the basic and the allowances. With the pre-CERT-1
        # source restored the basic is the file's salary as of the issued month, so a partial-month base_salary does
        # not move it, and the figure is the same 6000 it was.
        assert source['salary_source']=='salary_history'
        assert source['basic_field']=='Employee.basic_salary'
        assert D(values['salary'])==D('6000.00')


def test_integral_amount_retry_does_not_duplicate_audit(pgapp):
    c=pgapp;tok,item_id,_=create(c)
    for _ in range(2):
        r=c.post(f'/payroll/items/{item_id}/allowances',data=payload(tok,housing='100',transport='0'),follow_redirects=False)
        assert 'error' not in r.headers['location']
    with c.factory() as db:
        assert len(list(db.scalars(select(AuditLog).where(AuditLog.action=='payroll_allowances_updated'))))==1
    with pytest.raises(DBAPIError):
        with c.factory.begin() as db:
            db.execute(text("UPDATE payroll_item_allowances SET amount='NaN'::numeric WHERE payroll_item_id=:i"),{'i':item_id})


def test_overlong_certificate_refused_instead_of_clipped():
    from app.salary_certificate_text import paragraphs
    values=dict(employee_name='Synthetic',national_id='00000000000000',start_date='2020-01-01',date='2026-11-30',salary='100.00',salary_words_ar='كلمة '*70,salary_words_zh='壹佰埃及镑整',latin_name='Synthetic',bank_ar='بنك تجريبي',bank_zh='示例银行')
    with pytest.raises(ValueError):paragraphs(values)


def test_decision_2_typed_total_difference_warns_and_never_blocks(pgapp):
    from app.salary_certificate_text import FIELDS
    c = pgapp; tok, item_id, run_id = create(c)
    for step in ('approve', 'close'):
        r = c.post(f'/payroll/runs/{run_id}/{step}', data={'csrf_token': tok}, follow_redirects=False)
        assert r.status_code == 303 and 'error' not in r.headers['location']
    from app.models import Employee
    with c.factory() as db:
        employee_id = db.get(PayrollItem, item_id).employee_id
        employee = db.get(Employee, employee_id)
        employee.national_id = '00000000000000'
        db.commit()
    with c.factory() as db:
        source, values = certificate_source(db, employee_id)
    page = c.get(f'/forms/salary-certificate?employee_id={employee_id}').text
    assert 'id="certificate-difference"' in page and 'hidden' in page
    assert 'تنبيه: المبلغ المكتوب يختلف عن المبلغ المحسوب من الرواتب المقفلة. راجعه قبل الطباعة.' in page
    assert f'const computedTotal="{source["total"]}"' in page
    for lang, needle in (('en', 'Warning: the typed amount differs from the amount calculated from the closed payroll.'),
                         ('zh', '提醒：所填金额与已结账工资的计算金额不一致')):
        c.get(f'/language/{lang}', headers={'referer': 'http://testserver/forms'}, follow_redirects=False)
        assert needle in c.get(f'/forms/salary-certificate?employee_id={employee_id}').text, lang
    c.get('/language/ar', headers={'referer': 'http://testserver/forms'}, follow_redirects=False)
    values.update(latin_name='Synthetic Employee', bank_ar='بنك تجريبي', bank_zh='示例银行', salary='6500.00')
    data = {k: values[k] for k in FIELDS}
    data.update(csrf_token=tok, employee_id=str(employee_id), digest=source['digest'], confirmed='yes', output='print')
    r = c.post('/forms/salary-certificate/issue', data=data)
    # It pinned the refusal (the typed total had to be the month's own total). That refusal is reverted for the reason
    # above: the sheet prints the typed figure, and the review page's difference sentence still tells the clerk first.
    assert r.status_code == 200


def test_a_foreign_employee_is_certified_with_the_passport_line(pgapp):
    """CERT-D (9 Dec 2026): a foreign employee has no 14-digit national ID, so the form refused to certify them at
    all. The passport is now accepted, and the printed line is named after it in all three sheets - a passport must
    never print under the name "national ID"."""
    from app.models import Employee
    from app.salary_certificate_text import paragraphs
    from app.models import PayrollRun
    c=pgapp;_,item_id,run_id=create(c)
    with c.factory.begin() as db:
        db.get(PayrollRun,run_id).status='closed'  # CERT-1: only a closed or approved month is a source
        employee_id=db.get(PayrollItem,item_id).employee_id
        employee=db.get(Employee,employee_id)
        employee.nationality='syrian'
        employee.passport_number='N1234567'
    with c.factory() as db:
        source,values=certificate_source(db,employee_id)
        assert source['id_kind']=='passport'
        assert values['id_kind']=='passport' and values['national_id']=='N1234567'
        # The route fills the typed fields; the source leaves them blank (see test_decision_2_* below).
        values.update(latin_name='Synthetic Foreigner', bank_ar='بنك تجريبي', bank_zh='测试银行')
        ar,zh,en=paragraphs(values)
    assert 'رقم جواز السفر: N1234567' in ' '.join(ar)
    assert 'Passport No. N1234567' in ' '.join(en)
    assert '护照号：N1234567' in ' '.join(zh)
    assert c.get(f'/forms/salary-certificate?employee_id={employee_id}').status_code==200


def test_the_certificate_review_page_names_where_the_salary_came_from(pgapp):
    """CERT-B (reviewer, 9 Dec 2026): certificate_source computed salary_source and the review page never showed it, so
    the clerk could not see which payroll the figure came from before issuing."""
    from app.models import PayrollRun
    c = pgapp
    _, item_id, run_id = create(c)
    with c.factory.begin() as db:  # CERT-1: only a closed or approved month is a source
        db.get(PayrollRun, run_id).status = 'closed'
    with c.factory() as db:
        employee_id = db.get(PayrollItem, item_id).employee_id
        source, _values = certificate_source(db, employee_id)
    page = c.get(f'/forms/salary-certificate?employee_id={employee_id}')
    assert page.status_code == 200
    assert 'مصدر الراتب' in page.text, page.text[:400]
    # The page prints the sentence the owner reads, not the stored code: `_salary_source_label` maps salary_history to
    # «من سجل الرواتب». The assertion below used to require the raw code, which an Arabic screen must never print.
    from app.main import _salary_source_label
    assert source['salary_source'] == 'salary_history'
    assert _salary_source_label(source['salary_source']) in page.text


def test_a_stored_arabic_name_is_dropped_from_the_chinese_block_and_kept_in_the_arabic_one():
    """The case the fixture above cannot reach: this record stores the name in Arabic (11 Dec 2026)."""
    from app.salary_certificate_text import paragraphs
    arabic, chinese, _english = paragraphs({
        "employee_name": "موظف تجريبي", "latin_name": "Synthetic Employee", "national_id": "29001011234567",
        "id_kind": "national", "bank_ar": "بنك تجريبي", "bank_zh": "示例银行", "salary": "6000.00",
        "start_date": "2024-01-01", "date": "2026-12-09",
    })
    sentence = next(line for line in chinese if "兹证明" in line)
    assert "Synthetic Employee" in sentence, sentence
    assert "موظف تجريبي" not in sentence, sentence
    assert not any("\u0600" <= c <= "\u06ff" for line in chinese for c in line), chinese
    assert any("موظف تجريبي" in line for line in arabic), arabic

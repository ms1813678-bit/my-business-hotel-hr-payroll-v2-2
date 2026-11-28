"""Actual database HTTP termination decision: audit rows only, nothing posted."""
import json
import re
from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.leave_exact_read import exact_ledger_balance
from app.leave_workflow import add_balance_entry
from app.models import (LeaveRegisterEntry, LeaveType, AdminAccount, AuditLog, Department, Employee, EmployeeServicePeriod,
    LeaveBalanceTransaction, PayrollItem, PayrollRun)
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_completed_year_source import prior_year  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Decision-Only-1500!'
END = '2025-12-31'


def counts():
    with SessionLocal() as db:
        return (db.scalar(select(func.count()).select_from(LeaveBalanceTransaction)),
                db.scalar(select(func.count()).select_from(PayrollItem)),
                db.scalar(select(func.count()).select_from(AuditLog).where(
                    AuditLog.action == 'leave_termination_annual_decision')))


def field(page, name):
    match = re.search(rf'name="{name}" value="([^"]*)"', page.text)
    assert match, name + ' missing'
    return match.group(1)


def add_payroll_item(db, employee, status, month):
    run = PayrollRun(period_start=date(2025, month, 1), period_end=date(2025, month, 28),
        pay_date=date(2025, month, 28), status=status, created_by='synthetic')
    db.add(run); db.flush()
    item = PayrollItem(payroll_run_id=run.id, employee_id=employee.id,
        employee_code_snapshot=employee.code, employee_name_snapshot=employee.full_name,
        department_name_snapshot='Synthetic', position_snapshot='Synthetic',
        salary_basis=Decimal('3000.00'), base_salary=Decimal('3000.00'), daily_hours=Decimal(8),
        performance_bonus=Decimal('600.00'))
    db.add(item); db.flush()
    return item.id


def test_real_termination_decision_http_records_audit_only(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    period = db.scalar(select(EmployeeServicePeriod).where(
        EmployeeServicePeriod.employee_id == employee.id))
    period.end_date = date(2025, 12, 31)
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    other_dept = Department(name='Synthetic other', active=True)
    db.add(other_dept); db.flush()
    other = Employee(code='SYN-OTHER', full_name='Synthetic other', department_id=other_dept.id,
        position='Synthetic', hire_date=date(2025, 1, 1), status='active',
        basic_salary=Decimal(3000), daily_hours=Decimal(8))
    db.add(other); db.flush()
    # The ledger holds 3 more days than the projection through the last work day: the cap must
    # follow the projection, never the ledger.
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    add_balance_entry(db, employee_id=employee.id, leave_type=annual, transaction_type='adjustment',
        days_delta=Decimal(3), reason='Synthetic ledger-only days', actor='synthetic')
    ledger_total = exact_ledger_balance(db, employee.id, annual.id)
    own_item = add_payroll_item(db, employee, 'approved', 11)   # approved run is allowed
    other_item = add_payroll_item(db, other, 'draft', 10)
    own_item2 = add_payroll_item(db, employee, 'draft', 9)
    username, selection_id, employee_id = actor.username, args['selection_id'], employee.id
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    before = counts()
    url = f'/leave/termination-decision/{selection_id}'
    with TestClient(main.app) as client:
        assert client.get(url).status_code in (401, 403)
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        page = client.get(url, params={'end_work_date': END})
        assert page.status_code == 200, page.text[:250]
        assert page.headers['cache-control'] == 'no-store'
        assert 'الرصيد حتى آخر يوم عمل' in page.text and 'لا يحدد الحد' in page.text
        assert 'غير مبنية (بند 9)' in page.text
        assert client.get(url, params={'end_work_date': '2025-12-30'}).status_code == 400
        assert client.get(url, params={'end_work_date': 'x'}).status_code == 400
        assert client.get('/leave/termination-decision/not-hex').status_code == 400

        def form(**over):
            """A reviewed form: the token comes from a preview of the same values, as the screen does."""
            fresh = client.get(url, params={'end_work_date': END})
            data = dict(csrf_token=field(fresh, 'csrf_token'), end_work_date=END,
                operation_token=field(fresh, 'operation_token'), mode='none', days='',
                payroll_item_id='', reason='قرار تجريبي', human_confirmed='yes', intent='save')
            data.update(over)
            ask = {k: v for k, v in data.items() if k != 'human_confirmed'}
            ask.update(intent='preview', csrf_token=field(fresh, 'csrf_token'),
                operation_token=field(fresh, 'operation_token'))
            shown = client.post(url, data=ask)
            if shown.status_code == 200:
                data.update({k: v for k, v in over.items() if k == 'operation_token'} or
                    {'operation_token': field(shown, 'operation_token')})
            return data
        cap = Decimal(re.search(r'الحد الأعلى للأيام المقررة</td><td><bdi>([-0-9.]+)', page.text).group(1))
        ledger_text = re.search(r'لا يحدد الحد\)</td><td><bdi>([-0-9.]+)', page.text).group(1)
        assert Decimal(ledger_text) == Decimal(str(ledger_total)).quantize(Decimal('0.01')) and cap < Decimal(ledger_text)
        # Between the cap and the ledger balance: refused, because the ledger does not set the cap.
        assert client.post(url, data=form(mode='days', days=str(cap + Decimal('0.5')))).status_code == 400
        # Refusals, each with an otherwise complete valid form.
        assert client.post(url, data=form(mode='days', days=str(cap + 1))).status_code == 400
        assert client.post(url, data=form(human_confirmed='no')).status_code == 400
        assert client.post(url, data=form(end_work_date='2025-12-30')).status_code == 400
        assert client.post(url, data=form(payroll_item_id=str(other_item))).status_code == 400
        assert client.post(url, data=form(mode='days', days='0')).status_code == 400
        assert client.post(url, data=form(csrf_token='wrong')).status_code in (400, 403)
        no_token = form(); del no_token['csrf_token']
        assert client.post(url, data=no_token).status_code in (400, 403)
        # A token reviewed for another selection or tampered is refused.
        assert client.post(url, data=form(operation_token='x' * 20)).status_code == 400
        assert client.post('/leave/termination-decision/' + '0' * 64, data=form()).status_code == 400
        assert counts() == before
        # Preview writes nothing, and shows the typed values.
        preview = client.post(url, data=form(intent='preview', mode='days', days='1',
            payroll_item_id=str(own_item), human_confirmed=None))
        assert preview.status_code == 200 and 'value="1"' in preview.text
        assert counts() == before
        # Preview/save binding: every shown value is bound into the token. Change one after the
        # preview and the save is refused with the clear message, writing nothing.
        base_values = dict(mode='days', days='1', payroll_item_id=str(own_item), reason='قرار تجريبي')
        for change in (dict(mode='all'), dict(days='0.5'), dict(payroll_item_id=str(own_item2)),
                       dict(reason='سبب آخر')):
            bound = form(**base_values)
            bound.update(change)
            refused = client.post(url, data=bound)
            assert refused.status_code == 400 and 'عاين من جديد' in refused.text, change
        assert counts() == before
        # The payroll basis changes after the preview: refused as stale.
        bound = form(**base_values)
        with SessionLocal() as edit:
            edit.get(PayrollItem, own_item).performance_bonus = Decimal('650.00')
            edit.commit()
        refused = client.post(url, data=bound)
        assert refused.status_code == 400 and 'أساس الراتب' in refused.text
        with SessionLocal() as edit:
            edit.get(PayrollItem, own_item).performance_bonus = Decimal('600.00')
            edit.commit()
        assert counts() == before
        # Reviewer proof: preview 1 day on basic 3000, then switch to "none" AND change the stored
        # basic to 9000: the preview token must not authorise either change.
        bound = form(mode='days', days='1', payroll_item_id=str(own_item))
        with SessionLocal() as edit:
            edit.get(PayrollItem, own_item).salary_basis = Decimal('9000.00')
            edit.commit()
        assert client.post(url, data=dict(bound, mode='none', days='')).status_code == 400
        refused = client.post(url, data=bound)
        assert refused.status_code == 400 and 'أساس الراتب' in refused.text
        with SessionLocal() as edit:
            edit.get(PayrollItem, own_item).salary_basis = Decimal('3000.00')
            edit.commit()
        assert counts() == before
        # The cap is pinned to the final work day: release is evaluated on END + 1 day, whatever today is,
        # never today (spy on the evidence read), so a later "today" cannot change it.
        import app.leave_termination_decision as decision_module
        seen = []
        real_read = decision_module.read_termination_evidence

        def spy(*a, **k):
            seen.append(k['release_evaluated_on'])
            return real_read(*a, **k)
        monkeypatch.setattr(decision_module, 'read_termination_evidence', spy)

        later = client.get(url, params={'end_work_date': END})
        assert later.status_code == 200 and seen and set(seen) == {date(2026, 1, 1)}
        later_cap = Decimal(re.search(r'الحد الأعلى للأيام المقررة</td><td><bdi>([-0-9.]+)', later.text).group(1))
        assert later_cap == cap
        # Real fixture with earned != released != ledger: with release evaluated ON the last work day
        # (option 0) the first full month is not finished, so released 0, earned 1.50, ledger 4.50.
        monkeypatch.setattr(decision_module, 'RELEASE_DAYS_AFTER_END', 0)
        held = client.get(url, params={'end_work_date': END})
        assert held.status_code == 200
        pick = lambda label: Decimal(re.search(label + r'[^<]*</td><td><bdi>([-0-9.]+)', held.text).group(1))
        assert pick('الرصيد حتى آخر يوم عمل') == 0 and pick('الحد الأعلى للأيام المقررة') == 0
        assert pick('الرصيد المكتسب قبل الإفراج') == Decimal('1.50') and pick('الرصيد الحالي في السجل') == Decimal('4.50')
        assert '<bdi>2025-12-31</bdi>' in held.text and '<bdi>2026-01-01</bdi>' in later.text
        monkeypatch.undo()
        monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
        monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
        # Save, then replay of the same submission: one row only.
        first = form(mode='all', payroll_item_id=str(own_item))
        done = client.post(url, data=first)
        assert done.status_code == 200 and 'termination-decision-saved' in done.text
        assert client.post(url, data=first).status_code == 200
        assert counts()[2] == before[2] + 1
        # Freshness: source evidence changes after the review, so the old review is refused.
        reviewed = form(mode='none')
        with SessionLocal() as edit:
            add_balance_entry(edit, employee_id=employee_id,
                leave_type=edit.scalar(select(LeaveType).where(LeaveType.code == 'annual')),
                transaction_type='adjustment', days_delta=Decimal(1), reason='Synthetic late change',
                actor='synthetic')
            edit.commit()
        assert client.post(url, data=reviewed).status_code == 400
        assert counts()[2] == before[2] + 1
        # Amendment: a stale review (made before the save above) is refused; a fresh one is saved.
        stale = form(mode='all', payroll_item_id=str(own_item))
        fresh_form = form(mode='none')
        assert client.post(url, data=fresh_form).status_code == 200
        assert client.post(url, data=stale).status_code == 400   # was reviewed before the amendment
        assert counts()[2] == before[2] + 2
    after = counts()
    assert after[0] == before[0] + 1 and after[1] == before[1]   # +1 is the test's own late adjustment
    with SessionLocal() as check:
        rows = check.scalars(select(AuditLog).where(AuditLog.action == 'leave_termination_annual_decision')
            .order_by(AuditLog.id)).all()
        assert [json.loads(r.new_value)['mode'] for r in rows] == ['all', 'none']
        first_row, second_row = json.loads(rows[0].new_value), json.loads(rows[1].new_value)
        assert second_row['supersedes'] == first_row['operation_id'] and first_row['supersedes'] is None
        assert first_row['posted'] is False and first_row['feeds_clearance_dues'] is False
        assert first_row['basis']['run_status'] == 'approved' and first_row['basis']['employee_code']
        assert rows[0].entity_id == f'{employee_id}:{END}' and rows[0].reason == 'قرار تجريبي'

    # A real blocking issue (annual leave type inactive): zero cap, blockers shown, no positive save.
    with SessionLocal() as edit:
        edit.scalar(select(LeaveType).where(LeaveType.code == 'annual')).active = False
        edit.commit()
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        blocked = client.get(url, params={'end_work_date': END})
        assert blocked.status_code == 200, blocked.text[:200]
        assert 'نوع الإجازة السنوية غير مفعل' in blocked.text
        assert 'لا يمكن تسجيل أيام موجبة' in blocked.text
        assert Decimal(re.search(r'الحد الأعلى للأيام المقررة</td><td><bdi>([-0-9.]+)', blocked.text).group(1)) == 0
        fresh = client.get(url, params={'end_work_date': END})
        for values in (dict(mode='all'), dict(mode='days', days='0.5')):
            ask = dict(csrf_token=field(fresh, 'csrf_token'), end_work_date=END, mode='none', days='',
                payroll_item_id='', reason='x', intent='preview', operation_token=field(fresh, 'operation_token'))
            ask.update(values)
            shown = client.post(url, data=ask)
            assert shown.status_code == 200
            save = dict(ask, intent='save', human_confirmed='yes', operation_token=field(shown, 'operation_token'))
            assert client.post(url, data=save).status_code == 400, values
        assert counts()[2] == before[2] + 2
    with SessionLocal() as edit:
        edit.scalar(select(LeaveType).where(LeaveType.code == 'annual')).active = True
        edit.commit()

    # Evidence gap: an unrecorded register day makes the whole screen refuse.
    with SessionLocal() as edit:
        gap = edit.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id == employee_id,
            LeaveRegisterEntry.work_date == date(2025, 12, 15)))
        assert gap is not None
        gap.code = None   # unrecorded day: annual use unknown, not zero
        edit.commit()
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        # The evidence read itself refuses an unrecorded day: no balance, no save.
        assert client.get(url, params={'end_work_date': END}).status_code == 400
        assert counts()[2] == before[2] + 2

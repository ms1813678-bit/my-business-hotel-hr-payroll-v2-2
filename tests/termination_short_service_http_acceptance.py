"""Real HTTP: short-service leaver (default fixture hire) and the release-date pin. Synthetic data."""
import json
import re
from datetime import date
from decimal import Decimal

import pytest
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


def field(page, name):
    match = re.search(rf'name="{name}" value="([^"]*)"', page.text)
    assert match, name + ' missing'
    return match.group(1)


def test_release_pin_and_short_service_default_fixture(prior_year, monkeypatch):
    """Default fixture hire (25 Nov 2025) with END 31 Dec 2025 is a short-service leaver (hire day
    and last day both counted). The projection rows stay information; the cap is zero, and the
    release evaluation date is still pinned to END + 1 (writer default) whatever today is."""
    db, employee, kinds, args = prior_year
    period = db.scalar(select(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == employee.id))
    period.end_date = date(2025, 12, 31)
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    annual = db.scalar(select(LeaveType).where(LeaveType.code == 'annual'))
    add_balance_entry(db, employee_id=employee.id, leave_type=annual, transaction_type='adjustment',
        days_delta=Decimal(3), reason='Synthetic ledger-only days', actor='synthetic')
    username, selection_id = actor.username, args['selection_id']
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    url = f'/leave/termination-decision/{selection_id}'
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        page = client.get(url, params={'end_work_date': END})
        assert page.status_code == 200 and 'استحقاق الإجازة ملغى' in page.text
        cap = Decimal(re.search(r'الحد الأعلى للأيام المقررة</td><td><bdi>([-0-9.]+)', page.text).group(1))
        assert cap == 0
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
        assert later_cap == cap == 0
        # Real fixture with earned != released != ledger: with release evaluated ON the last work day (option 0) the
        # 25 Nov hire has already released on 1 Dec (Mo 4 Dec 2026 20:55), so released 1.50, nothing held, ledger 4.50.
        monkeypatch.setattr(decision_module, 'RELEASE_DAYS_AFTER_END', 0)
        held = client.get(url, params={'end_work_date': END})
        assert held.status_code == 200
        pick = lambda label: Decimal(re.search(label + r'[^<]*</td><td><bdi>([-0-9.]+)', held.text).group(1))
        assert pick('الرصيد حتى آخر يوم عمل') == Decimal('1.50') and pick('الحد الأعلى للأيام المقررة') == 0
        assert pick('الرصيد المكتسب قبل الإفراج') == Decimal('1.50') and pick('الرصيد الحالي في السجل') == Decimal('4.50')
        # The page prints the date the owner reads (dd/mm/yyyy), not the ISO string it is stored as.
        assert '<bdi>31/12/2025</bdi>' in held.text and '<bdi>01/01/2026</bdi>' in later.text
        monkeypatch.undo()

    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    employee_id = employee.id
    with SessionLocal() as edit:   # now three annual days taken before the end, and a payroll basis
        for n in (10, 11, 12):
            entry = edit.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id == employee_id,
                LeaveRegisterEntry.work_date == date(2025, 12, n)))
            assert entry is not None
            entry.code = 'A'
        own_item = add_payroll_item(edit, edit.get(Employee, employee_id), 'approved', 11)
        edit.commit()
    def taken_days(day):
        with SessionLocal() as edit:
            return edit.scalar(select(func.count()).select_from(LeaveRegisterEntry).where(
                LeaveRegisterEntry.employee_id == employee_id, LeaveRegisterEntry.code == 'A',
                LeaveRegisterEntry.work_date >= day, LeaveRegisterEntry.work_date <= date(2025, 12, 31)))
    expected_taken = taken_days(date(2025, 11, 25))
    assert expected_taken >= 3
    before_short = counts()
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        short = client.get(url, params={'end_work_date': END, 'payroll_item_id': str(own_item)})
        assert short.status_code == 200, short.text[:300]
        assert 'استحقاق الإجازة ملغى' in short.text and 'أقل من ستة أشهر' in short.text
        assert Decimal(re.search(r'الحد الأعلى للأيام المقررة</td><td><bdi>([-0-9.]+)', short.text).group(1)) == 0
        shown_days = Decimal(re.search(r'الإجازة السنوية المأخوذة \(تُخصم\)</td><td><bdi>([-0-9.]+)', short.text).group(1))
        assert shown_days == expected_taken
        shown_amount = Decimal(re.search(r'مبلغ الخصم للعلم[^<]*</td><td><bdi>([-0-9.]+)', short.text).group(1))
        assert shown_amount == (Decimal(expected_taken) * Decimal(3000) / 30).quantize(Decimal('0.01'))  # basic only, bonus excluded
        # Mo 4 Dec 2026 22:05 : the short-service line now says the amount is used in the dues screens.
        assert 'يُستخدم في شاشات المستحقات ولا يُرحّل' in short.text
        # Without a payroll basis the amount is unavailable, never guessed.
        nobasis = client.get(url, params={'end_work_date': END})
        assert 'غير متاح — اختر بند راتب وأياما مأخوذة' in nobasis.text
        # Positive days are impossible (cap zero), saving "all" records zero days.
        fresh = client.get(url, params={'end_work_date': END, 'payroll_item_id': str(own_item)})
        base = dict(csrf_token=field(fresh, 'csrf_token'), end_work_date=END, mode='days', days='1',
            payroll_item_id=str(own_item), reason='قرار تجريبي', intent='preview',
            operation_token=field(fresh, 'operation_token'))
        assert client.post(url, data=base).status_code == 200      # preview shows nothing valid
        # HR acknowledges the alerts the screen showed, as it does on the real form: the acknowledgment gates the save,
        # so a save without it is refused for that reason and not for the one this line is about (12 Dec 2026).
        save = dict(base, intent='save', human_confirmed='yes', alerts_acknowledged='yes')
        assert client.post(url, data=save).status_code == 400
        # And the reverse: the same save with the confirmation but without the acknowledgment is refused, by name.
        unacknowledged = client.post(url, data=dict(base, intent='save', human_confirmed='yes'))
        assert unacknowledged.status_code == 400
        assert 'راجعت التنبيهات' in unacknowledged.text, unacknowledged.text[:200]
        base.update(mode='all', days='')
        shown = client.post(url, data=base)
        assert shown.status_code == 200
        done = client.post(url, data=dict(base, intent='save', human_confirmed='yes', alerts_acknowledged='yes',
            operation_token=field(shown, 'operation_token')))
        assert done.status_code in (200, 303), done.text[:200]
    after_short = counts()
    assert after_short[0] == before_short[0] and after_short[1] == before_short[1]   # nothing posted
    assert after_short[2] == before_short[2] + 1
    with SessionLocal() as check:
        row = check.scalars(select(AuditLog).where(AuditLog.action == 'leave_termination_annual_decision')
            .order_by(AuditLog.id.desc()).limit(1)).first()
        payload = json.loads(row.new_value)
        assert payload['under_six_months'] is True and payload['entitlement_cancelled'] is True
        from fractions import Fraction
        assert Fraction(payload['days']) == 0 and Fraction(payload['deduction_days']) == expected_taken
        assert Decimal(payload['deduction_amount']) == shown_amount
        assert payload['posted'] is False and payload['feeds_clearance_dues'] is False
        assert payload['deduction_valuation'].startswith('owner decision 29 Nov')

    # Hardening: replay, stale evidence, other employee's basis, changed basis, amendment.
    with SessionLocal() as edit:
        other_dept = Department(name='Synthetic other', active=True)
        edit.add(other_dept); edit.flush()
        other = Employee(code='SYN-OTHER', full_name='Synthetic other', department_id=other_dept.id,
            position='Synthetic', hire_date=date(2025, 1, 1), status='active',
            basic_salary=Decimal(3000), daily_hours=Decimal(8))
        edit.add(other); edit.flush()
        other_item = add_payroll_item(edit, other, 'draft', 10)
        edit.commit()
    before_hard = counts()
    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303

        def reviewed(**over):
            fresh = client.get(url, params={'end_work_date': END, 'payroll_item_id': str(own_item)})
            data = dict(csrf_token=field(fresh, 'csrf_token'), end_work_date=END, mode='none', days='',
                payroll_item_id=str(own_item), reason='قرار تجريبي', intent='preview',
                operation_token=field(fresh, 'operation_token'))
            data.update(over)
            shown = client.post(url, data=data)
            assert shown.status_code == 200, shown.text[:200]
            return dict(data, intent='save', human_confirmed='yes', alerts_acknowledged='yes',
                operation_token=field(shown, 'operation_token'))
        # Another employee's payroll item is refused, also for a short leaver, and writes nothing.
        fresh_other = client.get(url, params={'end_work_date': END, 'payroll_item_id': str(other_item)})
        assert fresh_other.status_code == 400                       # the review itself refuses it
        forged = reviewed()
        forged['payroll_item_id'] = str(other_item)                  # swapped after a valid review
        assert client.post(url, data=forged).status_code == 400
        assert counts() == before_hard
        # Stale evidence: an annual day is added after the review, the save is refused.
        stale = reviewed()
        with SessionLocal() as edit:
            day = edit.scalar(select(LeaveRegisterEntry).where(LeaveRegisterEntry.employee_id == employee_id,
                LeaveRegisterEntry.work_date == date(2025, 12, 13)))
            previous_code = day.code
            day.code = 'A'
            edit.commit()
        assert client.post(url, data=stale).status_code == 400
        assert counts() == before_hard
        # The fresh review shows the larger deduction (one more taken day).
        again = client.get(url, params={'end_work_date': END, 'payroll_item_id': str(own_item)})
        more = Decimal(re.search(r'الإجازة السنوية المأخوذة \(تُخصم\)</td><td><bdi>([-0-9.]+)', again.text).group(1))
        assert more == expected_taken + (0 if previous_code == 'A' else 1)
        # Payroll basis changed after the review: refused as stale.
        basis_stale = reviewed()
        with SessionLocal() as edit:
            edit.get(PayrollItem, own_item).salary_basis = edit.get(PayrollItem, own_item).salary_basis + 1
            edit.commit()
        assert client.post(url, data=basis_stale).status_code == 400
        with SessionLocal() as edit:
            edit.get(PayrollItem, own_item).salary_basis = edit.get(PayrollItem, own_item).salary_basis - 1
            edit.commit()
        assert counts() == before_hard
        # Save once; replaying the same submission writes nothing more; a second reviewed save
        # amends (supersedes) and the latest row carries the new deduction.
        first = reviewed()
        assert client.post(url, data=first).status_code == 200
        assert counts()[2] == before_hard[2] + 1
        assert client.post(url, data=first).status_code == 200
        assert counts()[2] == before_hard[2] + 1
        second = reviewed(reason='تعديل القرار')
        assert client.post(url, data=second).status_code == 200
        assert counts()[2] == before_hard[2] + 2
    with SessionLocal() as check:
        rows = check.scalars(select(AuditLog).where(AuditLog.action == 'leave_termination_annual_decision')
            .order_by(AuditLog.id.desc()).limit(2)).all()
        newest, older = json.loads(rows[0].new_value), json.loads(rows[1].new_value)
        assert newest['supersedes'] == older['operation_id'] and rows[0].reason == 'تعديل القرار'
        assert newest['deduction_amount'] == older['deduction_amount'] and newest['entitlement_cancelled'] is True
    assert counts()[0] == before_short[0] and counts()[1] == before_short[1] + 1   # only the extra synthetic payroll item

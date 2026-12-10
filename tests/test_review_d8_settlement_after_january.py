"""D8, the settlement half - the annual settlement of a completed year must keep working after the next year's first
month is posted, and it must settle the completed year's numbers, not the new year's.

The screen takes its source from the completed December of the year being settled. It used to read the employee's
newest month earning instead, so posting January of the next year hid the completed December and the screen answered
400 for a settlement that was fine. The same wrong source would have settled the new year: the review numbers are
pinned here before and after the January posting and must be identical (Main, 10 Dec 2026; decision at
knowledge/decisions/my-business-hotel-leave-attendance-rules.md:54: January may be recorded before the previous year
is closed; the close is required only before a cash-out or a carry-over, and the settlement is both).
"""
import re
import secrets
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app import main
from app.db import SessionLocal
from app.leave_month_earning import apply_month_earning, review_month_earning
from app.models import AdminAccount, LeaveRegisterEntry
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Review-D8-Settlement-1500!'
IDENTITY = ('actor_id', 'session_id', 'session_version', 'expected_epoch')
SUMMARY = re.compile(r'<dl class="form-grid annual-summary">(.*?)</dl>', re.S)


def test_annual_settlement_of_2025_keeps_its_numbers_after_january_2026_is_posted(prior_year, monkeypatch):
    db, employee, _kinds, args = prior_year
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    root = '/leave/annual-settlement/' + args['selection_id']
    db.commit()

    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)

    # availability has to start on or after the day the settlement is reviewed
    settle_from = date.today() + timedelta(days=1)

    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303

        def review_numbers():
            """The numbers the owner reads before confirming, straight off the review the screen renders."""
            page = client.post(root + '/review', data=dict(csrf_token=token(client.get(root)),
                reviewed_on=date.today().isoformat(), payroll_item_id='',
                available_from=settle_from.isoformat(),
                available_through=(settle_from + timedelta(days=90)).isoformat(),
                reason='Synthetic D8 settlement'))
            assert page.status_code == 200, page.text[:300]
            found = SUMMARY.search(page.text)
            assert found, 'the settlement review shows no summary'
            return found.group(1)

        # control: with only 2025 posted, the settlement opens and settles 2025
        before_page = client.get(root)
        assert before_page.status_code == 200, before_page.text[:300]
        before_numbers = review_numbers()
        assert before_numbers.strip()

        # post a real January 2026 earning for the same confirmed source
        month, evaluated = date(2026, 1, 1), date(2026, 1, 31)
        call = dict(selection_id=args['selection_id'], month_start=month, evaluated_on=evaluated,
            current_insurance_years={(employee.id, month): None},
            age_evaluation_dates={month: evaluated},
            **{k: args[k] for k in IDENTITY})
        day = month
        while day <= evaluated:
            db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day, code='',
                source='synthetic', recorded_by='synthetic'))
            day += timedelta(days=1)
        db.flush()
        reviewed = review_month_earning(db, **call)
        apply_month_earning(db, operation_id=secrets.token_hex(32),
            reviewed_digest=reviewed['reviewed_digest'], human_confirmed=True,
            reason='Synthetic January earning for review D8', **call)
        db.commit()

        after_page = client.get(root)
        assert after_page.status_code == 200, after_page.text[:300]
        # the settled year is still 2025: the same numbers, to the day and to the pound
        assert review_numbers() == before_numbers

"""D8 - the carry grant from a completed year must keep working after the next year's first month is posted.

The grant screen resolves its source year from the employee's newest month earning and requires that
month to be a December. The moment January of the new year is posted, the newest earning is a January,
so the grant for the completed year refuses. The test proves the causality itself: the same screen
answers 200 before the January earning is posted and must still answer 200 after it.
"""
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

PASSWORD = 'Synthetic-Review-D8-1500!'
IDENTITY = ('actor_id', 'session_id', 'session_version', 'expected_epoch')


def test_carry_grant_from_2025_still_opens_after_january_2026_is_posted(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    root = '/leave/carry-grant/' + args['selection_id']
    db.commit()

    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)

    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        # control: with only 2025 months posted, the 2025 grant opens
        before = client.get(root)
        assert before.status_code == 200, before.text[:300]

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
        apply_month_earning(db, operation_id=format(13, '064x'),
            reviewed_digest=reviewed['reviewed_digest'], human_confirmed=True,
            reason='Synthetic January earning for review D8', **call)
        db.commit()

        after = client.get(root)
        assert after.status_code == 200, after.text[:300]
        # the completed year being granted is still 2025
        assert '2025' in after.text

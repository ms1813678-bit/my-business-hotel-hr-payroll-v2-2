"""D8 - the carry grant from a completed year must keep working after the next year's first month is posted.

The grant screen computes its source from the completed December of the year being granted, and refuses
until that December exists. It used to read the employee's newest month earning instead, so posting
January of the next year hid the completed December: the screen answered 400, and had it not refused, the
grant would have been computed for 2026. The test proves the causality itself: the same screen answers 200
with the 2025 source before the January earning is posted, and must still answer 200 with the 2025 source
after it (Main, 10 Dec 2026, decision at knowledge/decisions/my-business-hotel-leave-attendance-rules.md:54:
January may be recorded before the previous year is closed; the close is required only before a carry-over).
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

        # availability has to start on or after the day the grant is reviewed
        grant_from = date.today() + timedelta(days=1)

        def review_source_year():
            """The year the grant is computed from, read off the review the owner confirms."""
            page = client.post(root + '/review', data=dict(csrf_token=token(client.get(root)),
                leave_type_id=str(kinds['W']), available_from=grant_from.isoformat(),
                available_through=(grant_from + timedelta(days=90)).isoformat(),
                reason='Synthetic D8 grant'))
            assert page.status_code == 200, page.text[:300]
            found = re.search(r'سنة المصدر</dt><dd><bdi>(\d{4})</bdi>', page.text)
            assert found, 'the review summary names no source year'
            return found.group(1)

        # the source is the completed 2025 year, and the grant knows it
        assert review_source_year() == '2025'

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

        after = client.get(root)
        assert after.status_code == 200, after.text[:300]
        # the completed year being granted is still 2025
        assert '2025' in after.text
        # and the grant is computed from that completed December, not from the January posting: the source year stays
        # 2025 and the availability year stays 2026 (Main, 10 Dec 2026 - the wrong year is the real defect, not the 400)
        assert review_source_year() == '2025'

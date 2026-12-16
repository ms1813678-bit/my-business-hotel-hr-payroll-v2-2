"""D7 - a debit attributed to the earning year must reach the late-year remainder.

A manual adjustment (and a cash-out) writes a ledger row with transaction_type='adjustment' and an
explicit earning_year. The screen that shows what is preserved for the following year reads only
'leave_use'/'leave_reversal' rows, so the debit disappears: the row keeps showing the same preserved
days after one day of that year's balance was taken. This test applies a real one-day adjustment for
2025 through the real kernel, then reads the screen the way an operator does, and asserts the two
numbers move by exactly that day.
"""
import re
from datetime import date
from uuid import uuid4
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app import main
from app.db import SessionLocal, engine
from app.leave_exact_adjustment import (ExactAdjustment, adjustment_evidence_digest,
                                        apply_reviewed_exact_adjustment)
from app.models import AdminAccount
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa: F401
from tests.test_leave_historical_evidence import history_context  # noqa: F401
from tests.test_leave_completed_year_source import prior_year  # noqa: F401
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Review-D7-1500!'


def row_days(html: str, code: str) -> dict:
    """The printed row for one employee: hire, earned, used, preserved, released, held, earliest."""
    for chunk in html.split('<tr>'):
        if f'>{code}<' in chunk:
            cells = re.findall(r'<bdi>(.*?)</bdi>', chunk.split('</tr>')[0])
            assert len(cells) >= 7, chunk[:400]
            return dict(hire=cells[0], earned=cells[1], used=cells[2], preserved=cells[3])
    raise AssertionError(f'no row for {code}')


def test_earning_year_debit_reaches_the_preserved_remainder(prior_year, monkeypatch):
    db, employee, kinds, args = prior_year
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    employee_id, code, annual_id = employee.id, employee.code, kinds['A']
    db.commit()

    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)

    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        before = client.get('/leave/late-year-preservation', params={'year': '2025'})
        assert before.status_code == 200, before.text[:300]
        first = row_days(before.text, code)
        assert first['preserved'] != '—' and first['used'] != '—', first

        proposal = ExactAdjustment(employee_id=employee_id, leave_type_id=annual_id,
            days_delta=Decimal('-1'), reason='Synthetic earning-year debit for review D7',
            # A key of its own per run: the ledger refuses a second row with the same operation key, so a fixed
            # one made this test pass once per database and fail on every re-run in the same one (16 Dec 2026).
            operation_key=f'review-d7-earning-year-debit-{uuid4().hex[:12]}', earning_year=2025,
            released_on=date(2025, 12, 31))
        with SessionLocal() as session:
            reviewed = adjustment_evidence_digest(session, proposal)
        apply_reviewed_exact_adjustment(engine, proposal=proposal, actor_id=args['actor_id'],
            session_id=args['session_id'], session_version=args['session_version'],
            reviewed_digest=reviewed)

        after = client.get('/leave/late-year-preservation', params={'year': '2025'})
        assert after.status_code == 200, after.text[:300]
        second = row_days(after.text, code)

    assert float(second['used']) == pytest.approx(float(first['used']) + 1, abs=0.011), (first, second)
    assert float(second['preserved']) == pytest.approx(float(first['preserved']) - 1, abs=0.011), (first, second)

def test_the_preview_says_when_it_shows_only_part_of_the_year(prior_year, monkeypatch):
    """A silent cut at 500 showed a short list that looked like the whole year (review P4, 16 Dec 2026)."""
    from datetime import date as _date
    from decimal import Decimal as _Decimal

    from app.leave_late_year_routes import LATE_YEAR_PREVIEW_LIMIT
    from app.models import Employee

    db, employee, kinds, args = prior_year
    actor = db.get(AdminAccount, args['actor_id'])
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    # The database is shared across this file, so the extra employee is removed again however the test ends.
    from sqlalchemy import delete, select

    db.execute(delete(Employee).where(Employee.code == 'SECOND-LATE'))
    db.add(Employee(code='SECOND-LATE', full_name='Second Late', department_id=employee.department_id,
                    position='Testing', hire_date=_date(2025, 11, 3), status='active',
                    basic_salary=_Decimal('100'), daily_hours=_Decimal('8')))
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr('app.leave_late_year_routes.LATE_YEAR_PREVIEW_LIMIT', 1)
    assert LATE_YEAR_PREVIEW_LIMIT == 500, 'the shipped page size is unchanged'

    with TestClient(main.app) as client:
        assert client.post('/login', data=dict(csrf_token=token(client.get('/login')), username=username,
                           password=PASSWORD), follow_redirects=False).status_code == 303
        page = client.get('/leave/late-year-preservation', params={'year': '2025'})
        assert page.status_code == 200, page.text[:300]
        # A year that has not finished yet renders the page with no rows: the page-size count is read there too, and
        # reading it before it was set answered 500 (shard 1/3, 16 Dec 2026). The year is asked for explicitly: with no
        # `year` the page reads last year, which is already over, so the request took the ready path and this assertion
        # passed against the broken code (reviewer, 16 Dec 2026). A year still ahead cannot take that path.
        ahead = str(date.today().year + 1)
        not_ready = client.get('/leave/late-year-preservation', params={'year': ahead})
        assert not_ready.status_code == 200, not_ready.text[:300]
        assert 'يُقيم حفظ أواخر السنة بعد نهاية سنة الاستحقاق.' in not_ready.text
    try:
        assert 'المعاينة بتعرض أول 1 موظف من أصل' in page.text, page.text[:600]
    finally:
        db.execute(delete(Employee).where(Employee.code == 'SECOND-LATE'))
        db.commit()

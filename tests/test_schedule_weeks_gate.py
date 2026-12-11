"""A returned schedule week is finished; only a week the department never returned blocks the month.

Mo's decision (`knowledge/decisions/my-business-hotel-shift-schedules-and-three-source-review.md`, 5 Dec 2026 09:38
"الصح"): the weekly flow has no separate approval step - returning the schedule is enough, and approval happens at month
level. The month approval asked for `approved` weeks, which no route in the application can write, so a month whose
weeks were all returned was refused forever with a message pointing at a button that does not exist (Claude/ChatGPT
review, 11 Dec 2026). A draft week is still a real refusal, and the refusal names it.
"""
from datetime import date

import pytest

from app.ai_error_display import known_reason
from app.db import SessionLocal
from app.models import Department, ScheduleWeek
from app.schedule_return import draft_weeks_in_period

SEPT, OCT = date(2026, 10, 1), date(2026, 10, 31)


@pytest.fixture()
def db():
    with SessionLocal() as session:
        transaction = session.connection().begin_nested()
        department = Department(name="Synthetic schedule gate", active=True)
        session.add(department)
        session.flush()
        for week_start, status in ((date(2026, 10, 3), "returned"), (date(2026, 10, 10), "draft"),
                                   (date(2026, 10, 17), "approved"), (date(2026, 10, 24), "returned")):
            session.add(ScheduleWeek(department_id=department.id, week_start=week_start, status=status,
                                     created_by="synthetic"))
        session.flush()
        yield session, department.id
        transaction.rollback()
        session.rollback()


def own_week_ids(session, department_id):
    from sqlalchemy import select
    return set(session.scalars(select(ScheduleWeek.id).where(ScheduleWeek.department_id == department_id)))


def test_a_returned_week_is_not_a_week_that_blocks_the_month(db):
    session, department_id = db
    blocking = [w for w in draft_weeks_in_period(session, SEPT, OCT) if w[0] in own_week_ids(session, department_id)]
    assert [week_start for _id, week_start in blocking] == [date(2026, 10, 10)], (
        'a returned or legacy-approved week must not block the month: returning is the whole weekly flow')


def test_the_refusal_names_the_draft_week_in_every_language(db):
    session, department_id = db
    blocking = [w for w in draft_weeks_in_period(session, SEPT, OCT) if w[0] in own_week_ids(session, department_id)]
    _week_id, week_start = blocking[0]
    exc = ValueError(f"schedule_weeks_not_approved:{week_start.isoformat()}")
    for language in ("ar", "en", "zh"):
        sentence = known_reason(exc, language)
        assert sentence and week_start.isoformat() in sentence, (language, sentence)
    assert known_reason(exc, "en") != known_reason(ValueError("schedule_weeks_not_approved"), "en"), (
        'the sentence without a week must not be the one the application raises')

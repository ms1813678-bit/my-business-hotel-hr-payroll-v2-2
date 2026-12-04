"""Mo, 5 Dec 2026 00:51 (through Main, option 1): a leave confirmed in a new year cannot consume the previous year's balance
before that year's close is recorded. The gate runs inside confirm_leave, in the same transaction as the usage write, and
the AI confirm action carries the same identity as the route so both paths are refused the same way."""
from datetime import date
from decimal import Decimal

import pytest

from app.leave_workflow import confirm_leave
from app.models import LeaveRecord
from app.leave_year_transition import record_year_transition, review_year_transition
from tests.test_leave_year_transition import prepared, prior_year, history_context, context  # noqa: F401

KEYS = ('actor_id', 'session_id', 'session_version', 'expected_epoch')


def auth_of(args):
    return {k: args[k] for k in KEYS}


def draft(db, employee, kinds, start):
    record = LeaveRecord(employee_id=employee.id, leave_type_id=kinds['A'], start_date=start, end_date=start,
                         calendar_days=1, charged_days=Decimal(1), reason='Synthetic carry gate',
                         status='draft', created_by='synthetic')
    db.add(record)
    db.flush()
    return record


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 6}], indirect=True)
def test_a_new_year_leave_is_refused_until_the_old_year_close_is_recorded(prior_year):
    db, employee, kinds, args = prior_year
    record = draft(db, employee, kinds, date(2026, 1, 5))
    with pytest.raises(ValueError, match='Reviewed year-transition checkpoint required'):
        confirm_leave(db, record, 'synthetic', identity=auth_of(args))
    assert record.status == 'draft'


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 0}], indirect=True)
def test_a_new_year_leave_is_accepted_once_the_old_year_close_is_recorded(prior_year):
    db, employee, kinds, args = prior_year
    sources = prepared(prior_year)[1]
    call = dict(source_selections=sources, reason='Synthetic transition checkpoint')
    review = review_year_transition(db, **call)
    record_year_transition(db, operation_id='d' * 64, reviewed_digest=review['reviewed_digest'], human_confirmed=True, **call)
    record = draft(db, employee, kinds, date(2026, 1, 5))
    confirm_leave(db, record, 'synthetic', identity=auth_of(args))
    assert record.status == 'confirmed'


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 6}], indirect=True)
def test_a_same_year_leave_is_unchanged_by_the_gate(prior_year):
    db, employee, kinds, args = prior_year
    record = draft(db, employee, kinds, date(2025, 12, 1))
    confirm_leave(db, record, 'synthetic', identity=auth_of(args))
    assert record.status == 'confirmed'


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 6}], indirect=True)
def test_the_ai_confirm_action_is_refused_the_same_way_the_route_is(prior_year):
    from app.ai_agent import execute_plan
    db, employee, kinds, args = prior_year
    record = draft(db, employee, kinds, date(2026, 1, 5))
    plan = {'action': 'confirm_leave', 'record_id': record.id}
    with pytest.raises(ValueError, match='Full current identity required'):
        execute_plan(plan, 'synthetic', db=db)
    with pytest.raises(ValueError, match='Reviewed year-transition checkpoint required'):
        execute_plan(plan, 'synthetic', db=db, identity=auth_of(args))
    assert record.status == 'draft'

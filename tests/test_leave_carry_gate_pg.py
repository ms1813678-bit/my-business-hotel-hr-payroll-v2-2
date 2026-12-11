"""Mo, 5 Dec 2026 00:51 (option 1): a leave confirmed in a new year cannot consume the previous year's balance
before that year's close is recorded. The gate runs inside confirm_leave, in the same transaction as the usage write, and
the AI confirm action carries the same identity as the route so both paths are refused the same way."""
from datetime import date
from decimal import Decimal

import pytest

from app.leave_workflow import confirm_leave
from app.leave_year_transition import record_year_transition, review_year_transition
from app.models import LeaveRecord
from tests.test_leave_year_transition import context, history_context, prepared, prior_year  # noqa: F401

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
    # confirm_leave answers this refusal in the confirmer's own words now; the condition is unchanged
    # (11 Dec 2026).
    with pytest.raises(ValueError, match='قبل تأكيد إجازة في سنة جديدة'):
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
    # confirm_leave answers this refusal in the confirmer's own words now; the condition is unchanged
    # (11 Dec 2026).
    with pytest.raises(ValueError, match='قبل تأكيد إجازة في سنة جديدة'):
        execute_plan(plan, 'synthetic', db=db, identity=auth_of(args))
    assert record.status == 'draft'


class _StopAtTheGate(Exception):
    """Raised by the recording gate so the read stops the moment it takes one, before any SQL."""


class _PostgresBind:
    class dialect:
        name = 'postgresql'


class _BareDb:
    """Just enough of a session to walk read_workbook_source up to its gate.

    The bounded-workbook decorator reads and restores lock_timeout first, so `scalar` answers with a value it leaves
    alone (3000 ms) and `execute` is a no-op that never runs: the gate is reached before any statement.
    """
    def __init__(self):
        self.info = {}

    def get_bind(self):
        return _PostgresBind()

    def get_transaction(self):
        return None

    def scalar(self, *args, **kwargs):
        return 3000

    def execute(self, *args, **kwargs):
        return None


def _read_to_the_gate(monkeypatch, **kwargs):
    from datetime import date

    from app import department_workbook_source
    taken = []
    monkeypatch.setattr(department_workbook_source, 'take_exclusive_credential_gate',
                        lambda db, **rest: taken.append('exclusive') or (_ for _ in ()).throw(_StopAtTheGate()))
    monkeypatch.setattr(department_workbook_source, 'take_shared_credential_gate',
                        lambda db, **rest: taken.append('shared') or (_ for _ in ()).throw(_StopAtTheGate()))
    with pytest.raises(_StopAtTheGate):
        department_workbook_source.read_workbook_source(
            _BareDb(), department_id=1, employee_ids=(1,), window_start=date(2026, 1, 1),
            month_start=date(2026, 1, 1), policy_digest='a' * 64, expected_epoch=None, **kwargs)
    return taken


def test_the_workbook_source_read_takes_the_exclusive_gate_unless_the_caller_says_it_is_a_read(monkeypatch):
    """The default is the exclusive gate, and it has to stay that way because a money path takes that default.

    `verify_transition_for_month` (app/leave_year_transition.py:191) reads this source and is called from
    `require_transition_before_money` inside `confirm_leave` (app/leave_workflow.py:279), where the exclusive gate comes
    from `leave_write_guard` in the handler and not from the route decorator. A `writing=False` default would drop that
    lock from a money path silently, so the default is the exclusive one and only a caller that knows it is serving a
    read passes False (reviewer, 10 Dec 2026).
    """
    assert _read_to_the_gate(monkeypatch) == ['exclusive']


def test_the_workbook_source_read_takes_the_shared_gate_when_the_caller_says_it_is_a_read(monkeypatch):
    """The clearance screen and the printed sheet walk to this read as reads, and they must not queue on the gate."""
    assert _read_to_the_gate(monkeypatch, writing=False) == ['shared']

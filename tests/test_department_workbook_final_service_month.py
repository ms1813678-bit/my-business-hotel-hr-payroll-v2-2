"""A code after the last service day is read the same way in every month.

Reviewer's measurement (through Main, 9 Dec 2026): hire 25 Feb, last service day 15 Mar, an attendance code on
20 Mar. Projecting March raised 'Day evidence outside service conflicts with source.' and closed the screen,
while the same kind of row in April loaded and was flagged for review. Same input, two treatments: that is the
defect. A day after the final service end is evidence the termination review reports
(register_evidence_after_final_service_end_requires_review), not a conflict.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.department_workbook_projection import project_earned_workbook
from app.department_workbook_source import read_workbook_source
from app.leave_policy_preview import LeavePolicy
from app.models import EmployeeServicePeriod, LeaveRegisterEntry
from tests.test_department_workbook_source import source_context  # noqa: F401


def _serve(db, employee, start, end):
    db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=start, end_date=end))
    day = start
    while day <= end:
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day, code='',
            source='synthetic', recorded_by='synthetic', revision=1))
        day = date.fromordinal(day.toordinal() + 1)
    db.flush()


def _project(db, employee, args, month_start, months):
    args = {**args, 'month_start': month_start}
    facts = read_workbook_source(db, **args)
    policy = LeavePolicy(True, True, True, False, 'calendar', 'prorated', False, (90, 180))
    return project_earned_workbook(facts=facts, policy=policy,
        opening={(employee.id, code): Decimal(0) for code in ('A', 'H', 'W')},
        annual_tiers={(employee.id, date(2026, month, 1)): 15 for month in months})


@pytest.mark.parametrize('month_start,months', [
    (date(2026, 3, 1), (1, 2, 3)),   # the month the service ends in
    (date(2026, 4, 1), (1, 2, 3, 4)),  # a later month
])
def test_a_code_after_the_final_service_end_loads_in_the_final_month_and_in_a_later_month(
        source_context, month_start, months):  # noqa: F811
    db, employee, args = source_context
    _serve(db, employee, date(2026, 2, 25), date(2026, 3, 15))
    after = date(2026, 3, 20) if month_start.month == 3 else date(2026, 4, 1)
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=after, code='A',
        source='synthetic', recorded_by='synthetic', revision=1))
    db.flush()
    result = _project(db, employee, args, month_start, months)
    employed = result.employees[0].employed_dates
    # The row is not counted as a served day, and it does not close the projection either.
    assert after not in employed
    assert result.earned_only and not result.establishes_spendable_credit


def test_a_real_conflict_still_refuses_and_names_the_employee_and_the_day(source_context):  # noqa: F811
    db, employee, args = source_context
    _serve(db, employee, date(2026, 2, 25), date(2026, 3, 5))
    _serve(db, employee, date(2026, 3, 10), date(2026, 3, 15))
    gap_day = date(2026, 3, 7)
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=gap_day, code='A',
        source='synthetic', recorded_by='synthetic', revision=1))
    db.flush()
    with pytest.raises(ValueError) as refused:
        _project(db, employee, args, date(2026, 3, 1), (1, 2, 3))
    message = str(refused.value)
    assert 'outside service' in message
    assert str(employee.id) in message and gap_day.isoformat() in message
    assert 'Remove the code' in message


def test_the_screen_refusal_names_the_day_and_keeps_the_engine_detail():
    """The hotel owner reads which day to fix; the engine's own sentence stays underneath."""
    from types import SimpleNamespace
    from app.leave_termination_routes import refusal_text

    engine = ('Day evidence outside service conflicts with source: employee 41, day 2026-03-07. '
              'Remove the code on that day or correct the service period.')
    sentence, detail = refusal_text(ValueError(engine), SimpleNamespace(id=41, code='SYN-41'))
    assert '41' in sentence and '2026-03-07' in sentence
    assert 'شيل الكود' in sentence and 'صحّح فترة الخدمة' in sentence
    assert detail == engine
    # A refusal that carries no day still names the employee and says what to do, never just "unavailable".
    other, other_detail = refusal_text(ValueError('Bounded termination register history required.'),
                                       SimpleNamespace(id=41, code='SYN-41'))
    assert 'SYN-41' in other and 'راجع' in other and other_detail.startswith('Bounded termination')


def test_a_blank_service_gap_is_not_evidence_and_never_refuses(source_context):  # noqa: F811
    """A gap whose days are all blank used to be refused with 'Remove the code on that day' and no code on it."""
    db, employee, args = source_context
    _serve(db, employee, date(2026, 2, 25), date(2026, 3, 5))
    _serve(db, employee, date(2026, 3, 10), date(2026, 3, 15))
    day = date(2026, 3, 7)
    while day <= date(2026, 3, 9):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day, code='',
            source='synthetic', recorded_by='synthetic', revision=1))
        day = date.fromordinal(day.toordinal() + 1)
    db.flush()
    result = _project(db, employee, args, date(2026, 3, 1), (1, 2, 3))
    assert result.employees[0].employed_dates


def test_the_refusal_names_the_day_that_has_a_code_not_the_first_day_of_the_gap(source_context):  # noqa: F811
    db, employee, args = source_context
    _serve(db, employee, date(2026, 2, 25), date(2026, 3, 5))
    _serve(db, employee, date(2026, 3, 10), date(2026, 3, 15))
    for day, code in ((date(2026, 3, 7), ''), (date(2026, 3, 8), ''), (date(2026, 3, 9), 'A')):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=day, code=code,
            source='synthetic', recorded_by='synthetic', revision=1))
    db.flush()
    with pytest.raises(ValueError) as refused:
        _project(db, employee, args, date(2026, 3, 1), (1, 2, 3))
    assert '2026-03-09' in str(refused.value) and '2026-03-07' not in str(refused.value)

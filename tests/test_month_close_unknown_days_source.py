"""The unknown-days card says which source is missing, and the counter it prints does not move.

`/leave/month-review` printed «أيام غير معروفة: 31» and nothing else, so the reader could not tell a month that
received nothing from a month that received days and still has unclear ones. The line under the card answers that, and
the answer is derived from what the counter itself is computed from: `unknown_days = employed - known`, where a day is
known only when a day row carries a code the register understands.

Measured on 11 Dec 2026 against the real read model (May 2026, 31 employed days):
  no day rows at all                        -> unknown 31, registered_days 0
  a month note and nothing else             -> unknown 31, registered_days 0   (the note is not what the counter needs)
  two day rows, codes '' and 'W'            -> unknown 29, registered_days 2
  a third row with a blank code             -> unknown 29, registered_days 3   (a row whose code is not understood
                                                                               is not a known day)
So the discriminator is the day rows of the month, not the month note.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.db import SessionLocal
from app.i18n import translate_html
from app.leave_read_model import register_evidence_summary
from app.models import Department, Employee, EmployeeServicePeriod, LeaveMonthNote, LeaveRegisterEntry

MISSING = 'مفيش أي يوم مسجل للشهر: الإيصال هو المصدر الناقص، ارفع إيصال الشهر أو سجّل أيامه.'
REVIEW = 'الإيصال وصل وفيه أيام مش مفهومة: راجع الأيام دي قبل ما تستخدم الملخص.'


@pytest.fixture
def measured_month():
    with SessionLocal() as db:
        transaction = db.connection().begin_nested()
        department = Department(name='Synthetic unknown-days source', active=True)
        db.add(department)
        db.flush()
        employee = Employee(code='SYN-UNKNOWN-SOURCE', full_name='Synthetic only', department_id=department.id,
                            position='Synthetic', hire_date=date(2026, 1, 1), status='active',
                            basic_salary=Decimal(1), daily_hours=Decimal(8))
        db.add(employee)
        db.flush()
        db.add(EmployeeServicePeriod(employee_id=employee.id, start_date=date(2026, 1, 1), end_date=None,
                                     start_reason='synthetic', end_reason=None))
        db.flush()
        yield db, employee
        transaction.rollback()
        db.rollback()


def _summary(db, employee):
    from sqlalchemy import func, select
    db.expire_all()
    summary = register_evidence_summary(db, employee.id, date(2026, 5, 1), date(2026, 5, 31))
    recorded = db.scalar(select(func.count()).select_from(LeaveRegisterEntry).where(
        LeaveRegisterEntry.employee_id == employee.id,
        LeaveRegisterEntry.work_date >= date(2026, 5, 1),
        LeaveRegisterEntry.work_date <= date(2026, 5, 31)))
    return summary, recorded


def test_the_counter_moves_with_the_day_rows_and_not_with_the_month_note(measured_month):
    db, employee = measured_month
    empty, empty_rows = _summary(db, employee)
    assert (empty.unknown_days, empty_rows) == (31, 0)
    db.add(LeaveMonthNote(employee_id=employee.id, year=2026, month=5, notes='synthetic receipt only',
                          recorded_by='synthetic_operator'))
    db.flush()
    note_only, note_rows = _summary(db, employee)
    assert (note_only.unknown_days, note_rows) == (31, 0), (
        'a month note must not be treated as the source the counter is waiting for')
    db.add_all([LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 4), code='',
                                   source='synthetic_import', recorded_by='synthetic_operator'),
                LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 5), code='W',
                                   source='synthetic_import', recorded_by='synthetic_operator')])
    db.flush()
    with_rows, two_rows = _summary(db, employee)
    assert (with_rows.unknown_days, two_rows) == (29, 2)
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 6), code=None,
                              source='synthetic_import', recorded_by='synthetic_operator'))
    db.flush()
    blank_code, three_rows = _summary(db, employee)
    assert (blank_code.unknown_days, three_rows) == (29, 3), (
        'a row whose code is not understood is a row that arrived, not a known day')


def _page(unknown_days, registered_days):
    from app.main import templates

    evidence = {'service_evidence_missing': False, 'unknown_days': unknown_days, 'conflicting_dates': ()}
    rows = [{'employee_id': 1, 'code': 'SYN-1', 'name': 'Synthetic one', 'registered_days': registered_days,
             'evidence': evidence, 'overlapping_service': False, 'ready': False},
            {'employee_id': 2, 'code': 'SYN-2', 'name': 'Synthetic two', 'registered_days': registered_days,
             'evidence': evidence, 'overlapping_service': False, 'ready': False}]
    return templates.env.get_template('leave_month_close_preview.html').render(
        month='2026-05', close_stage='readiness',
        close_preview={'rows': rows, 'closed': False, 'payroll_blocked': False})


def test_the_two_states_print_two_different_lines_and_keep_the_counter():
    nothing = _page(31, 0)
    arrived = _page(29, 2)
    assert MISSING in nothing and REVIEW not in nothing
    assert REVIEW in arrived and MISSING not in arrived
    assert MISSING != REVIEW
    # The counter the card prints is the evidence's own number, unchanged by the line under it.
    assert '<span>أيام غير معروفة</span>: 31' in nothing
    assert '<span>أيام غير معروفة</span>: 29' in arrived


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_both_lines_speak_the_page_language(language):
    for page, sentence in ((_page(31, 0), MISSING), (_page(29, 2), REVIEW)):
        localized = translate_html(page, language)
        assert sentence not in localized, f'{language} page kept the Arabic line'
        assert 'أيام غير معروفة' not in localized
    english = translate_html(_page(31, 0), 'en')
    other = translate_html(_page(29, 2), 'en')
    assert 'the receipt is the missing source' in english
    assert 'some days are still unclear' in other
    assert english != other

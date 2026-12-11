"""The unknown-days card says which source is missing, and the counter it prints does not move.

`/leave/month-review` printed «أيام غير معروفة: 31» and nothing else, so the reader could not tell a month that
received nothing from a month that received days and still has unclear ones. The line under the card answers that.

The answer is taken from the page's own read path: `read_close_day_preview` counts the day rows recorded for the month
on the row it returns, and the template prints that number. So this test calls `read_close_day_preview` itself - not a
query of its own and not a hand-built row - and then renders the real template with the real result. Break the count
in the preview (`LeaveRegisterEntry.code != ''`, say) and the third state below fails.

Measured on 11 Dec 2026 against the read model (May 2026, 31 employed days):
  no day rows at all                        -> unknown 31, registered_days 0
  a month note and nothing else             -> unknown 31, registered_days 0   (the note is not what the counter needs)
  two day rows, codes '' and 'W'            -> unknown 29, registered_days 2
  a third row with a blank code             -> unknown 29, registered_days 3   (a row whose code is not understood
                                                                               is not a known day, but it did arrive)
"""
from calendar import monthrange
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
def preview_month(monkeypatch):
    import app.leave_close_day_preview as preview_module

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

        # The preview's own guards and its per-employee payroll read need a signed-in payroll session; the count under
        # test is the preview's, so those two are replaced and nothing else. The evidence each row carries is still the
        # real summary for the real month.
        monkeypatch.setattr(preview_module, 'policy_read_guard', lambda *a, **k: None)

        def real_days(session, *, employee_id, year, month, **identity):
            first, last = date(year, month, 1), date(year, month, monthrange(year, month)[1])
            return dict(evidence=register_evidence_summary(session, employee_id, first, last),
                        ready=False, overlapping_service=False, digest='synthetic')

        monkeypatch.setattr(preview_module, 'read_payroll_days', real_days)

        def preview():
            return preview_module.read_close_day_preview(
                db, month=date(2026, 5, 1), actor_id=1, session_id=1, session_version=1, expected_epoch=1)

        yield db, employee, preview
        transaction.rollback()
        db.rollback()


def _row(preview_result):
    rows = [row for row in preview_result['rows'] if row['code'] == 'SYN-UNKNOWN-SOURCE']
    assert len(rows) == 1, 'the preview did not return the synthetic employee'
    return rows[0]


def test_the_preview_counts_the_day_rows_and_not_the_month_note(preview_month):
    db, employee, preview = preview_month
    empty = _row(preview())
    assert (empty['evidence'].unknown_days, empty['registered_days']) == (31, 0)
    db.add(LeaveMonthNote(employee_id=employee.id, year=2026, month=5, notes='synthetic receipt only',
                          recorded_by='synthetic_operator'))
    db.flush()
    note_only = _row(preview())
    assert (note_only['evidence'].unknown_days, note_only['registered_days']) == (31, 0), (
        'a month note must not count as the source the counter is waiting for')
    db.add_all([LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 4), code='',
                                   source='synthetic_import', recorded_by='synthetic_operator'),
                LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 5), code='W',
                                   source='synthetic_import', recorded_by='synthetic_operator')])
    db.flush()
    two_rows = _row(preview())
    assert (two_rows['evidence'].unknown_days, two_rows['registered_days']) == (29, 2)
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 6), code=None,
                              source='synthetic_import', recorded_by='synthetic_operator'))
    db.flush()
    blank_code = _row(preview())
    assert (blank_code['evidence'].unknown_days, blank_code['registered_days']) == (29, 3), (
        'a row whose code is not understood arrived, and the preview must count it')


def _article(page):
    """The synthetic employee's own block: the page lists every employee in scope, and the other rows are not ours."""
    for chunk in page.split('<article')[1:]:
        if 'SYN-UNKNOWN-SOURCE' in chunk:
            return chunk
    raise AssertionError('the synthetic employee has no block on the page')


def _page(preview_result):
    from app.main import templates

    return templates.env.get_template('leave_month_close_preview.html').render(
        month='2026-05', close_stage='readiness',
        close_preview={'rows': preview_result['rows'], 'closed': False, 'payroll_blocked': False})


def test_the_card_reads_the_preview_and_prints_two_different_lines(preview_month):
    db, employee, preview = preview_month
    nothing = _article(_page(preview()))
    assert MISSING in nothing and REVIEW not in nothing
    assert '<span>أيام غير معروفة</span>: 31' in nothing
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 4), code='',
                              source='synthetic_import', recorded_by='synthetic_operator'))
    db.flush()
    arrived = _article(_page(preview()))
    assert REVIEW in arrived and MISSING not in arrived
    assert MISSING != REVIEW
    assert '<span>أيام غير معروفة</span>: 30' in arrived


@pytest.mark.parametrize('language', ['en', 'zh'])
def test_both_lines_speak_the_page_language(preview_month, language):
    db, employee, preview = preview_month
    for sentence in (MISSING,):
        localized = translate_html(_article(_page(preview())), language)
        assert sentence not in localized, f'{language} page kept the Arabic line'
        assert 'أيام غير معروفة' not in localized
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2026, 5, 4), code='',
                              source='synthetic_import', recorded_by='synthetic_operator'))
    db.flush()
    localized = translate_html(_article(_page(preview())), language)
    assert REVIEW not in localized
    assert 'أيام غير معروفة' not in localized
    english = translate_html(_article(_page(preview())), 'en')
    assert 'some days are still unclear' in english

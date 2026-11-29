"""3هـ rehearsal: one synthetic department, one month, the whole file loop at realistic size.

System export -> manager fills it -> inspect the returned file -> compare with a raw fingerprint export ->
review states. Synthetic names and codes only. Review only: nothing here registers attendance, hours or pay.
"""
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.department_fingerprint_review import preview_department_fingerprint_review
from app.department_workbook import (BALANCE_SHEET, ENTRY_SHEET, BalanceSnapshot, DepartmentWorkbookEmployee,
                                     build_department_workbook, inspect_department_return)
from app.fingerprint_evidence import parse_fingerprint_evidence
from tests.test_attendance_import import workbook_bytes

MONTH = date(2026, 11, 1)          # 30 days, starts on Sunday
DAYS = 30
COUNT = 14
LOGO = Path(__file__).resolve().parents[1] / 'app/static/hotel-logo-print-approved.png'


def build(count=COUNT, month=MONTH):
    snap = BalanceSnapshot(Decimal('1.50'), Decimal('8.25'), Decimal('2.00'))
    days = (date(month.year + (month.month == 12), month.month % 12 + 1, 1) - month).days
    staff = tuple(DepartmentWorkbookEmployee(
        i + 1, f'SYN{i + 1:02d}', f'موظف تجريبي {i + 1}', date(month.year, 1, 1),
        frozenset(month + timedelta(days=n) for n in range(days)), snap, snap, snap) for i in range(count))
    return build_department_workbook(department='قسم تجريبي', month_start=month, employees=staff,
                                     approved_print_logo=LOGO)


def fill(payload, plan):
    """plan: {(employee_index, day): code}. Employee rows start at row 7 on the entry sheet."""
    wb = load_workbook(BytesIO(payload))
    for (index, day), code in plan.items():
        wb[ENTRY_SHEET].cell(7 + index, day + 2).value = code
    out = BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()


def punches(rows):
    return workbook_bytes([('Att.log report', [['AC-No.', 'Name', 'Date', 'Check Time'], *rows])])


def review(plan, fingerprint_rows, count=COUNT):
    payload, manifest = build(count)
    returned = inspect_department_return(fill(payload, plan), manifest)
    aliases = {f'SYN{i + 1:02d}': i + 1 for i in range(count)}
    fp = parse_fingerprint_evidence(punches(fingerprint_rows), filename='fingerprint.xlsx', verified_aliases=aliases)
    return manifest, returned, preview_department_fingerprint_review(department=returned, fingerprint=fp)


def day_of(result, employee_id, day):
    return next(d for d in result.days if d.employee_id == employee_id and d.department_work_date == MONTH.replace(day=day))


def test_export_has_one_row_per_employee_and_every_day_of_the_month():
    payload, manifest = build()
    wb = load_workbook(BytesIO(payload))
    assert wb.sheetnames == [BALANCE_SHEET, ENTRY_SHEET]
    assert len(manifest.employees) == COUNT
    returned = inspect_department_return(payload, manifest)
    assert not returned.issues and len(returned.days) == COUNT * DAYS
    assert all(d.code is None for d in returned.days)


def test_untouched_return_with_a_full_fingerprint_file_marks_every_day_unknown_not_present():
    rows = [[f'SYN{i + 1:02d}', 'x', MONTH + timedelta(days=n), '08:00 16:00'] for i in range(COUNT) for n in range(DAYS)]
    _, _, result = review({}, rows)
    assert Counter(d.review_state for d in result.days) == {'unknown_department_day': COUNT * DAYS}
    assert not result.unmatched_occurrences
    assert all(not d.eligible_for_registration for d in result.days)
    assert not result.establishes_attendance_or_balance


def test_realistic_month_gives_the_expected_review_states_and_never_registers_anything():
    plan, rows = {}, []
    for e in range(COUNT):                       # everyone: P on weekdays, W on Fri, with matching punches
        for n in range(DAYS):
            day, weekday = n + 1, (MONTH + timedelta(days=n)).weekday()
            if weekday == 4:
                plan[(e, day)] = 'W'
            else:
                plan[(e, day)] = 'P'
                rows.append([f'SYN{e + 1:02d}', 'x', MONTH + timedelta(days=n), '08:01 16:05'])
    plan[(0, 3)] = 'A'; rows.append(['SYN01', 'x', MONTH + timedelta(days=2), '09:00'])      # annual leave but a punch
    plan[(1, 4)] = 'S'; rows[:] = [r for r in rows if not (r[0] == 'SYN02' and r[2] == MONTH + timedelta(days=3))]
    plan[(2, 5)] = 'U'; rows[:] = [r for r in rows if not (r[0] == 'SYN03' and r[2] == MONTH + timedelta(days=4))]
    # Nov 6 2026 is a Friday, so each employee has 4 W days (Nov 6, 13, 20, 27); employee 4's Nov 6 is overridden to P below,
    # which leaves 14*4-1 = 55 W days, plus the one S day = 56 leave days without a punch.
    plan[(3, 6)] = 'P'; rows[:] = [r for r in rows if not (r[0] == 'SYN04' and r[2] == MONTH + timedelta(days=5))]   # P, no punch
    rows.append(['NOSUCH', 'ghost', MONTH + timedelta(days=9), '08:00'])                     # unknown card number
    manifest, returned, result = review(plan, rows)
    states = Counter(d.review_state for d in result.days)
    assert sum(states.values()) == COUNT * DAYS
    assert day_of(result, 1, 3).review_state == 'explicit_leave_with_calendar_punch_needs_review'
    assert day_of(result, 2, 4).review_state == 'explicit_leave_no_punch_required'
    assert day_of(result, 3, 5).review_state == 'explicit_absence_needs_source_review'
    assert day_of(result, 4, 6).review_state == 'presence_without_calendar_punch_needs_review'
    assert day_of(result, 5, 2).review_state == 'presence_needs_shift_direction_review'
    assert dict(states) == {'presence_needs_shift_direction_review': 361, 'presence_without_calendar_punch_needs_review': 1,
                            'explicit_leave_no_punch_required': 56, 'explicit_leave_with_calendar_punch_needs_review': 1,
                            'explicit_absence_needs_source_review': 1}
    assert len(result.unmatched_occurrences) == 1 and result.unmatched_occurrences[0]['employee_id'] is None
    assert all(not d.eligible_for_registration for d in result.days)
    assert not result.establishes_attendance_or_balance
    assert returned.source_sha256 == result.department_sha256


def test_overnight_security_shift_keeps_each_punch_on_its_calendar_date():
    plan = {(0, 10): 'P', (0, 11): 'P'}
    rows = [['SYN01', 'x', date(2026, 11, 10), '20:00'], ['SYN01', 'x', date(2026, 11, 11), '08:05']]
    _, _, result = review(plan, rows)
    for day in (10, 11):
        d = day_of(result, 1, day)
        assert len(d.calendar_date_occurrences) == 1
        assert d.review_state == 'presence_needs_shift_direction_review'
        assert 'calendar_date_only_shift_and_direction_unresolved' in d.issues


def test_early_morning_punch_stays_on_its_own_calendar_date_and_is_not_moved_to_the_previous_day():
    plan = {(0, 10): 'P', (0, 11): 'P'}
    rows = [['SYN01', 'x', date(2026, 11, 10), '20:00'], ['SYN01', 'x', date(2026, 11, 11), '02:00']]
    _, _, result = review(plan, rows)
    d10, d11 = day_of(result, 1, 10), day_of(result, 1, 11)
    assert [p['punch_at'].strftime('%d %H:%M') for p in d10.calendar_date_occurrences] == ['10 20:00']
    assert [p['punch_at'].strftime('%d %H:%M') for p in d11.calendar_date_occurrences] == ['11 02:00']
    assert not result.unmatched_occurrences


def test_three_punches_and_exact_duplicates_are_kept_and_flagged():
    plan = {(0, 1): 'P', (1, 1): 'P'}
    rows = [['SYN01', 'x', MONTH, '08:00 12:00 16:00'], ['SYN02', 'x', MONTH, '08:00 08:00 16:00']]
    _, _, result = review(plan, rows)
    assert len(day_of(result, 1, 1).calendar_date_occurrences) == 3
    assert 'duplicate_occurrences_retained' not in day_of(result, 1, 1).issues
    assert len(day_of(result, 2, 1).calendar_date_occurrences) == 3
    assert 'duplicate_occurrences_retained' in day_of(result, 2, 1).issues


def test_punches_outside_the_month_are_unmatched_and_do_not_touch_any_day():
    plan = {(0, 1): 'P'}
    rows = [['SYN01', 'x', date(2026, 10, 31), '08:00'], ['SYN01', 'x', date(2026, 12, 1), '08:00']]
    _, _, result = review(plan, rows)
    assert len(result.unmatched_occurrences) == 2
    assert day_of(result, 1, 1).review_state == 'presence_without_calendar_punch_needs_review'


def test_same_inputs_give_identical_review_twice():
    plan = {(0, 1): 'P', (1, 2): 'A'}
    rows = [['SYN01', 'x', MONTH, '08:00 16:00']]
    first = review(plan, rows)[2]
    second = review(plan, rows)[2]
    assert [(d.employee_id, d.department_work_date, d.review_state, d.issues) for d in first.days] == \
           [(d.employee_id, d.department_work_date, d.review_state, d.issues) for d in second.days]


@pytest.mark.parametrize('month,days', [(date(2026, 12, 1), 31), (date(2028, 2, 1), 29), (date(2027, 2, 1), 28)])
def test_month_lengths_including_leap_february_and_december_roll_over(month, days):
    payload, manifest = build(3, month)
    returned = inspect_department_return(payload, manifest)
    assert not returned.issues and len(returned.days) == 3 * days
    assert max(d.work_date for d in returned.days) == month.replace(day=days)


def test_a_code_outside_the_allowed_list_is_refused_at_the_workbook_return_not_guessed():
    payload, manifest = build()
    returned = inspect_department_return(fill(payload, {(0, 1): 'Z'}), manifest)
    assert returned.issues or any(d.issue for d in returned.days)
    fp = parse_fingerprint_evidence(punches([['SYN01', 'x', MONTH, '08:00']]), filename='f.xlsx', verified_aliases={'SYN01': 1})
    # The integrity guard fires first. The later 'Supported explicit department day codes' check in the review
    # is a second line that a real return cannot reach, so it is not asserted here.
    with pytest.raises(ValueError, match='source-integrity review first'):
        preview_department_fingerprint_review(department=returned, fingerprint=fp)


def test_absence_code_with_a_punch_that_day_is_sent_to_review_not_confirmed():
    _, _, result = review({(0, 7): 'U'}, [['SYN01', 'x', date(2026, 11, 7), '08:00 16:00']])
    d = day_of(result, 1, 7)
    assert d.review_state == 'absence_with_calendar_punch_needs_review'
    assert len(d.calendar_date_occurrences) == 2 and not d.eligible_for_registration

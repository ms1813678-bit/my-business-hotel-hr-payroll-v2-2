"""The hotel's monthly attendance sheet: the blank cell is a working day only where the rule allows it.

Every workbook here is built by this file, never the owner's real sheet. The two directions are tested
together: a blank inside a real day cell of a known employee inside his service is work, and a blank
anywhere else is missing evidence with a reason. `test_every_rule_goes_red_when_it_is_broken` then patches
each guard away and shows the assertion above it stops holding, so no test here passes for a reason other
than the rule it names.
"""
from datetime import date
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import Workbook
from openpyxl.styles import PatternFill

from app import attendance_month_grid as grid
from app.attendance_month_grid import (
    GridEmployee,
    MonthGridStructureError,
    read_month_grid,
    resolve_month_grid,
)

DEFAULT_ROWS = [
    ('1', 'سامح', {1: 'W', 3: 'A', 5: 'U'}),
    ('2', 'حسام', {2: 'H', 4: 'S'}),
    ('3', 'رانيا', {}),
]
EMPLOYEES = [
    GridEmployee(1, '1', 'سامح', date(2025, 1, 1)),
    GridEmployee(2, '2', 'حسام', date(2025, 1, 1)),
    GridEmployee(3, '3', 'رانيا', date(2025, 1, 1)),
]


def build(*, days=31, rows=None, counts=True, short_rows=(), header_days=None,
          extra_day_column=False, overrides=None, title='ديسمبر', second_sheet=False,
          style_last_day=(), total_row=False, code_header='كود', name_header='الاسم',
          serial_column=False):
    """A synthetic monthly grid: employee rows by day columns, count columns at the end."""
    rows = DEFAULT_ROWS if rows is None else rows
    overrides = overrides or {}
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title
    sheet.append(['M.Y. Business Hotel | حضور شهري'])
    sheet.append([])
    head = ['م'] if serial_column else []
    head += [code_header, name_header, *(header_days or range(1, days + 1))]
    if counts:
        head += ['W', 'A', 'S', 'U', 'H', 'اجمالي']
    if extra_day_column:
        head += [days + 1]
    sheet.append(list(head))
    for position, (code, name, marks) in enumerate(rows, start=1):
        values = [position] if serial_column else []
        values += [code, name, *(marks.get(day) for day in range(1, days + 1))]
        values += [0, 0, 0, 0, 0, 0] if counts else []
        if code in short_rows:
            values = values[:7 + (1 if serial_column else 0)]
        sheet.append(values)
        for (row_code, day), value in list(overrides.items()):
            if row_code == code:
                sheet.cell(sheet.max_row, 2 + day, value)
                overrides.pop((row_code, day))
    for code in style_last_day:
        for row_index in range(4, sheet.max_row + 1):
            if str(sheet.cell(row_index, 1 + (1 if serial_column else 0)).value) == code:
                sheet.cell(row_index, 2 + days + (1 if serial_column else 0)).fill = PatternFill('solid', fgColor='FFC0CB')
    if total_row:
        sheet.append(['الإجمالي'])
    if second_sheet:
        other = workbook.create_sheet('نسخة')
        other.append(['كود', 'الاسم', *range(1, days + 1)])
        other.append(['1', 'سامح'])
    out = BytesIO()
    workbook.save(out)
    workbook.close()
    return out.getvalue()


def read(payload, *, month=12, year=2026):
    return read_month_grid(payload, source_identity='synthetic:month-grid', year=year, month=month)


def resolve(payload, *, employees=EMPLOYEES, month=12, year=2026):
    return resolve_month_grid(read(payload, month=month, year=year), employees=employees)


def outcomes(row):
    return [(day.work_date.day, day.status, day.code, day.reason) for day in row.days]


# ---- the direction that must read as work ---------------------------------------------------------

def test_a_blank_day_cell_of_a_known_employee_inside_service_is_a_working_day():
    """The owner's rule of 10 Dec 2026 13:30: the blank cell is a working day, the letters are exceptions."""
    result = resolve(build())
    samah = result.rows[0]
    assert samah.worked_days == 28            # 31 days less W, A and U
    assert outcomes(samah)[1] == (2, 'worked', None, None)
    assert samah.days[1].is_work


def test_every_letter_comes_back_as_its_own_letter_and_never_as_work():
    result = resolve(build(rows=[('1', 'سامح', {1: 'W', 2: 'A', 3: 'S', 4: 'U', 5: 'H'})]))
    samah = result.rows[0]
    assert [day.code for day in samah.days[:5]] == ['W', 'A', 'S', 'U', 'H']
    assert all(day.status == 'code' and not day.is_work for day in samah.days[:5])
    assert samah.code_counts == {'W': 1, 'A': 1, 'S': 1, 'U': 1, 'H': 1}
    assert samah.worked_days == 26


def test_a_coloured_empty_cell_is_a_real_cell_so_its_blank_is_still_work():
    """The hotel colours its day cells. A styled cell with no letter is present in the file, so the row
    reaches the last day and the blank in it is a working day, not a missing column."""
    coloured = resolve(build(counts=False, rows=[('1', 'سامح', {1: 'W'})], style_last_day=('1',)))
    plain = resolve(build(counts=False, rows=[('1', 'سامح', {1: 'W'})]))
    assert coloured.rows[0].worked_days == 30
    assert plain.rows[0].worked_days == 0
    assert {day.reason for day in plain.rows[0].days} == {'row_incomplete'}


# ---- the direction that must read as missing evidence ---------------------------------------------

def test_a_row_that_stops_before_the_last_day_column_is_missing_evidence():
    """A row without its full day columns cannot say whether the rest was blank or absent: no day of it
    is work, and the reason names the defect."""
    result = resolve(build(short_rows=('2',)))
    husam = result.rows[1]
    assert husam.worked_days == 0
    assert {day.reason for day in husam.days} == {'row_incomplete'}
    assert len(husam.days) == 31
    assert result.rows[0].worked_days == 28      # the complete row beside it is untouched


def test_a_sheet_with_fewer_day_columns_than_the_month_is_refused_whole():
    """A truncated sheet: 25 day columns for a 31-day month. Every blank in it is untrustworthy, so the
    file is refused and no day is read as work."""
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(days=25))
    assert refusal.value.reason == 'day_column_count_mismatch'
    assert refusal.value.details == {'found': 25, 'expected': 31, 'sheet': 'ديسمبر'}


def test_a_column_claiming_to_be_another_day_is_refused():
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(extra_day_column=True))
    assert refusal.value.reason == 'extra_day_column'


def test_an_employee_the_directory_does_not_know_is_never_work():
    result = resolve(build(rows=[('9', 'شخص جديد', {})]))
    row = result.rows[0]
    assert row.employee_id is None and row.worked_days == 0
    assert {day.reason for day in row.days} == {'unknown_employee'}


def test_a_day_outside_the_service_period_is_missing_evidence_even_when_the_cell_is_blank():
    employees = [GridEmployee(1, '1', 'سامح', date(2026, 12, 10), date(2026, 12, 20))]
    result = resolve(build(rows=[('1', 'سامح', {})]), employees=employees)
    samah = result.rows[0]
    assert [day.status for day in samah.days[:9]] == ['insufficient'] * 9
    assert {day.reason for day in samah.days[:9]} == {'outside_service'}
    assert samah.worked_days == 11                     # days 10..20 only
    assert {day.reason for day in samah.days[20:]} == {'outside_service'}


def test_a_letter_outside_the_five_codes_is_missing_evidence():
    result = resolve(build(overrides={('1', 7): 'X'}))
    day = result.rows[0].days[6]
    assert day.status == 'insufficient' and day.reason == 'unknown_day_code'


def test_a_formula_in_a_day_cell_is_missing_evidence():
    result = resolve(build(overrides={('1', 8): '=1+1'}))
    day = result.rows[0].days[7]
    assert day.status == 'insufficient' and day.reason == 'formula_in_day_cell'


def test_the_same_employee_twice_in_one_sheet_is_missing_evidence_for_both_rows():
    rows = [('1', 'سامح', {}), ('1', 'سامح', {1: 'A'})]
    result = resolve(build(rows=rows))
    assert [row.worked_days for row in result.rows] == [0, 0]
    assert {day.reason for row in result.rows for day in row.days} == {'duplicate_employee_row'}


def test_count_columns_and_a_total_row_are_not_days_or_employees():
    evidence = read(build(total_row=True))
    assert len(evidence.day_columns) == 31
    assert len(evidence.count_columns) == 6
    assert len(evidence.rows) == 3


def test_two_sheets_claiming_the_same_month_are_refused():
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(second_sheet=True))
    assert refusal.value.reason == 'ambiguous_month_sheet'


def test_a_sheet_with_no_identity_columns_at_all_is_refused_rather_than_guessed():
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(code_header='ملاحظات', name_header='ملاحظة'))
    assert refusal.value.reason == 'identity_columns_not_found'


def test_a_serial_column_before_the_code_column_never_becomes_the_employee_code():
    evidence = read(build(rows=[('101', 'سامح', {1: 'A'})], serial_column=True))
    assert evidence.code_column == 1 and evidence.name_column == 2
    assert evidence.rows[0].code_value == '101'
    assert resolve(build(rows=[('101', 'سامح', {1: 'A'})], serial_column=True)).rows[0].employee_id == 1


def test_a_name_only_sheet_identifies_a_unique_name_and_still_refuses_an_unknown_one():
    payload = build(rows=[('', 'سامح', {1: 'A'}), ('', 'شخص جديد', {})], code_header='ملاحظات')
    result = resolve(payload)
    assert result.rows[0].employee_id == 1 and result.rows[0].issues == ('missing_employee_code',)
    assert result.rows[0].worked_days == 30
    assert result.rows[1].worked_days == 0
    assert {day.reason for day in result.rows[1].days} == {'unknown_employee'}


# ---- the old importers keep their own rule --------------------------------------------------------

def test_the_old_importers_blank_stays_unknown_and_untouched():
    """The blank is work in the hotel's own monthly sheet only. The department register and the twelve-month
    legacy reader keep "a blank is not recorded", and neither imports this module."""
    from app.leave_register_preview import normalize_register_code
    assert normalize_register_code(None).code is None
    assert normalize_register_code('').code is None
    for path in ('app/legacy_department_evidence.py', 'app/department_workbook.py',
                 'app/attendance_import.py'):
        assert 'attendance_month_grid' not in Path(path).read_text(encoding='utf-8')


# ---- proof that each test above goes red when its rule is broken -----------------------------------

def _patch(monkeypatch, name, value):
    monkeypatch.setattr(grid, name, value)


def test_the_row_rule_goes_red_when_a_short_row_is_accepted(monkeypatch):
    payload = build(short_rows=('2',))
    assert resolve(payload).rows[1].worked_days == 0
    _patch(monkeypatch, '_row_carries_day_block', lambda row: True)
    assert resolve(payload).rows[1].insufficient_days == 0
    assert resolve(payload).rows[1].worked_days == 29      # 31 days less its H and S letters


def test_the_service_rule_goes_red_when_a_day_outside_service_is_accepted(monkeypatch):
    payload = build(rows=[('1', 'سامح', {})])
    employees = [GridEmployee(1, '1', 'سامح', date(2026, 12, 10))]
    assert resolve(payload, employees=employees).rows[0].worked_days == 22   # days 10..31
    _patch(monkeypatch, '_inside_service', lambda employee, work_date: True)
    assert resolve(payload, employees=employees).rows[0].worked_days == 31


def test_the_identity_rule_goes_red_when_an_unknown_employee_is_accepted(monkeypatch):
    payload = build(rows=[('9', 'شخص جديد', {})])
    assert resolve(payload).rows[0].worked_days == 0
    _patch(monkeypatch, '_match_employee', lambda row, by_code, by_name, row_codes: (EMPLOYEES[0], None, ()))
    assert resolve(payload).rows[0].worked_days == 31


def test_the_code_rule_goes_red_when_an_unknown_letter_becomes_a_blank(monkeypatch):
    payload = build(overrides={('1', 7): 'X'})
    assert resolve(payload).rows[0].days[6].reason == 'unknown_day_code'
    _patch(monkeypatch, '_day_code', lambda value: (None, None))
    assert resolve(payload).rows[0].days[6].status == 'worked'


def test_the_month_length_rule_goes_red_when_a_short_sheet_is_accepted(monkeypatch):
    payload = build(days=25)
    with pytest.raises(MonthGridStructureError):
        read(payload)
    _patch(monkeypatch, '_days_in_month', lambda year, month: 25)
    assert len(read(payload).day_columns) == 25


# ---- three languages, and a gate that can report the defect it finds ------------------------------

def test_every_reason_and_refusal_sentence_has_arabic_english_and_chinese():
    """The owner's rule: three languages, every page pure. The reason a day is missing evidence reaches the
    screen, so each one carries all three, and the gate is not the only guard."""
    from app import i18n
    from app.attendance_grid_texts import TRIPLES
    assert len(TRIPLES) == len(grid.REASONS) + 10          # every reason, and every refusal sentence
    for arabic, english, chinese in TRIPLES:
        assert english.strip() and chinese.strip()
        assert i18n.EN.get(arabic) == english and i18n.ZH.get(arabic) == chinese
    for reason, sentence in grid.REASONS.items():
        assert (sentence, i18n.EN.get(sentence), i18n.ZH.get(sentence)) in TRIPLES, reason


def _run_gate(code, environment):
    import os
    import subprocess
    import sys
    env = {**os.environ, **environment}
    return subprocess.run([sys.executable, '-c', code], capture_output=True, env=env, check=False)


def test_the_i18n_gate_reports_arabic_on_a_windows_console_instead_of_dying():
    """The gate printed the Arabic it found on a cp1252 console and died with UnicodeEncodeError, so the
    message it was reporting never appeared (Windows job, 10 Dec 2026). The control run proves this test
    reproduces that console: the same Arabic printed without the script's reconfigure still dies."""
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'i18n_backend_audit.py'
    template = ("import runpy\n"
                "gate = runpy.run_path(__SCRIPT__, run_name='gate')\n"
                "empty = {name: {} for name in ('refusal_codes', 'internal_texts', 'http_details',\n"
                "    'reason_sentences', 'action_labels', 'unlabelled_actions', 'sync_conflicts',\n"
                "    'audit_reasons', 'owner_sentences', 'label_maps')}\n"
                "empty['label_maps'] = {'الموظف مش معروف في القاعدة': {'app/attendance_month_grid.py'}}\n"
                "gate['report'](empty)\n"
                "print('reported')\n")
    report = template.replace('__SCRIPT__', repr(str(script)))
    done = _run_gate(report, {'PYTHONIOENCODING': 'cp1252'})
    assert done.returncode == 0, done.stderr.decode('utf-8', 'replace')
    assert b'reported' in done.stdout
    control = _run_gate("print('الموظف مش معروف في القاعدة')", {'PYTHONIOENCODING': 'cp1252'})
    assert control.returncode != 0 and b'UnicodeEncodeError' in control.stderr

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
          serial_column=False, extra_columns=0, day_labels=None, style_days=True, holes=()):
    """A synthetic monthly grid: employee rows by day columns, count columns at the end."""
    rows = DEFAULT_ROWS if rows is None else rows
    overrides = overrides or {}
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title
    sheet.append(['M.Y. Business Hotel | حضور شهري'])
    sheet.append([])
    head = ['م'] if serial_column else []
    head += [code_header, name_header, *(day_labels or header_days or range(1, days + 1))]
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
        if style_days:
            # The hotel colours its day cells, so a blank cell is a cell that is really there. A short row
            # stays short: its cells past the cut are never written.
            through = 5 if code in short_rows else days
            for day in range(1, through + 1):
                if (code, day) in set(holes):
                    continue
                sheet.cell(sheet.max_row, 2 + day).fill = PatternFill('solid', fgColor='DDEBF7')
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
    if extra_columns:
        sheet.cell(1, sheet.max_column + extra_columns, 'ملاحظة')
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


def test_a_blank_cell_that_is_really_there_is_work_and_an_absent_cell_is_not():
    """The hotel colours its day cells, so a coloured cell with no letter is a real blank cell and a working
    day. A row whose cells were never written carries no evidence at all, and none of its days is work."""
    coloured = resolve(build(rows=[('1', 'سامح', {1: 'W'})]))
    plain = resolve(build(rows=[('1', 'سامح', {1: 'W'})], style_days=False))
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
    assert [day.status for day in samah.days[:9]] == ['outside_service'] * 9
    assert {day.reason for day in samah.days[:9]} == {'outside_service'}
    assert samah.worked_days == 11                     # days 10..20 only
    assert {day.reason for day in samah.days[20:]} == {'outside_service'}
    assert samah.outside_service_days == 20 and result.outside_service_employees == 1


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
    # Every reason, every refusal, the diagnosis and the summary. Raised from 12 to 13 on 12 Dec 2026 with the
    # wiring: the reader gained one refusal (`sheet_not_found`, a named sheet the file does not carry) and one row
    # note (`name_mismatch`), and both reach a screen.
    assert len(TRIPLES) == len(grid.REASONS) + 13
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


# ---- months that are not 31 days, a directory that repeats a person, and file bounds ---------------

def test_a_28_day_month_reads_28_columns_and_28_days():
    """February 2026 is in the 2026 data. A reader that only ever saw 31-day months would refuse it or read
    a day too many, and either one is money."""
    payload = build(days=28, rows=[('1', 'سامح', {1: 'W', 28: 'A'})])
    evidence = read(payload, month=2)
    result = resolve(payload, month=2)
    assert len(evidence.day_columns) == 28 and len(evidence.count_columns) == 6
    assert [day.work_date for day in result.rows[0].days][-1] == date(2026, 2, 28)
    assert result.rows[0].worked_days == 26                  # 28 less W and A
    assert result.rows[0].code_counts['A'] == 1 and result.rows[0].code_counts['W'] == 1


def test_a_30_day_month_reads_30_columns_and_30_days():
    payload = build(days=30, rows=[('1', 'سامح', {30: 'U'})])
    result = resolve(payload, month=4)                        # April 2026
    assert len(result.rows[0].days) == 30
    assert result.rows[0].days[-1].work_date == date(2026, 4, 30)
    assert result.rows[0].worked_days == 29


def test_a_february_sheet_carrying_a_29th_day_column_is_refused():
    """A leap-year sheet used for a common year: the column count is the month's, not a fixed number."""
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(days=29), month=2)
    assert refusal.value.reason == 'day_column_count_mismatch'
    assert refusal.value.details == {'found': 29, 'expected': 28, 'sheet': 'ديسمبر'}


def test_the_month_length_rule_goes_red_when_february_is_read_as_31_days(monkeypatch):
    payload = build(days=28)
    assert len(read(payload, month=2).day_columns) == 28
    _patch(monkeypatch, '_days_in_month', lambda year, month: 31)
    with pytest.raises(MonthGridStructureError) as refusal:
        read(payload, month=2)
    assert refusal.value.reason == 'day_column_count_mismatch'


def test_two_employees_sharing_a_code_in_the_directory_are_ambiguous_not_a_first_pick():
    employees = [GridEmployee(1, '7', 'سامح', date(2025, 1, 1)),
                 GridEmployee(2, '7', 'حسام', date(2025, 1, 1))]
    result = resolve(build(rows=[('7', 'سامح', {})]), employees=employees)
    assert result.rows[0].employee_id is None and result.rows[0].worked_days == 0
    assert {day.reason for day in result.rows[0].days} == {'ambiguous_employee'}


def test_two_employees_sharing_a_name_in_the_directory_are_ambiguous_not_a_first_pick():
    employees = [GridEmployee(1, '1', 'محمد علي', date(2025, 1, 1)),
                 GridEmployee(2, '2', 'محمد علي', date(2025, 1, 1))]
    result = resolve(build(rows=[('', 'محمد علي', {})], code_header='ملاحظات'), employees=employees)
    assert result.rows[0].employee_id is None and result.rows[0].worked_days == 0
    assert {day.reason for day in result.rows[0].days} == {'ambiguous_employee'}


def test_the_directory_ambiguity_rule_goes_red_when_the_first_candidate_is_taken(monkeypatch):
    employees = [GridEmployee(1, '7', 'سامح', date(2025, 1, 1)),
                 GridEmployee(2, '7', 'حسام', date(2025, 1, 1))]
    payload = build(rows=[('7', 'سامح', {})])
    assert resolve(payload, employees=employees).rows[0].worked_days == 0
    _patch(monkeypatch, '_match_employee',
           lambda row, by_code, by_name, row_codes: (by_code['7'][0], None, ()))
    assert resolve(payload, employees=employees).rows[0].worked_days == 31


def test_a_sheet_wider_than_the_column_limit_is_refused():
    payload = build(days=31, rows=[('1', 'سامح', {})], extra_columns=130)
    with pytest.raises(MonthGridStructureError) as refusal:
        read(payload)
    assert refusal.value.reason == 'file_bounds_exceeded'


def test_a_sheet_over_the_cell_and_row_limits_is_refused(monkeypatch):
    payload = build()
    _patch(monkeypatch, 'MAX_CELLS', 20)
    with pytest.raises(MonthGridStructureError) as refusal:
        read(payload)
    assert refusal.value.reason == 'file_bounds_exceeded'
    monkeypatch.undo()
    _patch(monkeypatch, 'MAX_ROWS', 3)
    with pytest.raises(MonthGridStructureError) as refusal:
        read(payload)
    assert refusal.value.reason == 'file_bounds_exceeded'


def test_the_file_bounds_rule_goes_red_when_the_limits_are_lifted(monkeypatch):
    payload = build()
    limits = {'MAX_CELLS': grid.MAX_CELLS, 'MAX_ROWS': grid.MAX_ROWS, 'MAX_COLUMNS': grid.MAX_COLUMNS}
    for name in limits:
        _patch(monkeypatch, name, 2)
    with pytest.raises(MonthGridStructureError):
        read(payload)
    for name, value in limits.items():
        monkeypatch.setattr(grid, name, value)
    assert len(read(payload).rows) == 3


# ---- the day strip starts at day 1, and a name that contradicts its code ---------------------------

def test_a_day_header_that_starts_at_day_two_is_refused():
    """Starting anywhere but day 1 shifts every date by a constant and still reads as a clean 31 columns, so
    it is refused rather than read one column off."""
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(days=31, day_labels=range(2, 33)))
    assert refusal.value.reason == 'day_header_not_found'


def test_a_day_header_with_a_gap_in_the_middle_is_refused():
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(days=31, day_labels=[*range(1, 11), *range(12, 33)]))
    assert refusal.value.reason == 'day_column_count_mismatch'


def test_a_day_header_that_repeats_a_day_is_refused():
    with pytest.raises(MonthGridStructureError) as refusal:
        read(build(days=31, day_labels=[*range(1, 11), 10, *range(11, 32)]))
    assert refusal.value.reason == 'day_column_count_mismatch'


def _shifted_run(values):
    """The failure mode the day-one rule exists for: a strip counted from whatever number it starts at."""
    for index, value in enumerate(values):
        number = grid._day_number(value)
        if number is None:
            continue
        length = 1
        while index + length < len(values) and \
                grid._day_number(values[index + length]) == number + length:
            length += 1
        if length >= 2:
            return index, length
    return -1, 0


def test_the_day_one_rule_goes_red_when_the_strip_is_counted_from_wherever_it_starts(monkeypatch):
    """A header whose days run 2..32 would read as a clean 31-column month with every date one column off,
    which is why the strip must start at day 1. Breaking that reads day 2's column as 1 December."""
    payload = build(days=31, day_labels=range(2, 33))
    with pytest.raises(MonthGridStructureError):
        read(payload)
    _patch(monkeypatch, '_day_run', _shifted_run)
    evidence = read(payload)
    result = resolve_month_grid(evidence, employees=EMPLOYEES)
    assert len(evidence.day_columns) == 31
    assert evidence.rows[0].day_values[0] == 'W'                  # the cell under the column headed 2
    assert result.rows[0].days[0].work_date == date(2026, 12, 1)  # read as 1 December


def test_a_name_that_contradicts_its_code_is_a_note_on_the_row():
    rows = [('1', 'اسم تاني', {})]
    result = resolve(build(rows=rows))
    row = result.rows[0]
    assert row.employee_id == 1 and row.issues == ('name_mismatch',)
    assert 'name_mismatch' in ' '.join(result.issues)
    assert row.worked_days == 31


def test_the_name_match_rule_goes_red_when_the_comparison_is_removed(monkeypatch):
    payload = build(rows=[('1', 'اسم تاني', {})])
    assert resolve(payload).rows[0].issues == ('name_mismatch',)
    _patch(monkeypatch, '_name_agrees', lambda employee, row: True)
    assert resolve(payload).rows[0].issues == ()


# ---- one reason for the sheet, when the sheet is what is wrong -------------------------------------

def test_a_sheet_whose_rows_stop_before_the_last_day_gives_one_reason_for_the_whole_sheet():
    """The case the real file will hit first: count columns present but empty, no coloured cells, so no row
    reaches the last day column. The rule is unchanged and no day becomes work, but the screen gets one
    sentence about the sheet instead of thirty-one identical reasons for each employee."""
    from app import i18n
    result = resolve(build(counts=False, style_days=False))
    diagnosis = result.diagnosis
    assert diagnosis is not None
    assert diagnosis.code == 'sheet_not_extended_to_last_day'
    assert (diagnosis.incomplete_rows, diagnosis.total_rows) == (3, 3)
    assert result.issues == ('sheet:sheet_not_extended_to_last_day',)      # one line, not one per day
    assert i18n.EN[diagnosis.sentence].startswith('The sheet does not reach the last day column')
    assert i18n.ZH[diagnosis.sentence]
    assert result.importable is False
    assert sum(row.worked_days for row in result.rows) == 0                 # the rule itself did not move


def test_a_healthy_sheet_carries_no_sheet_diagnosis_and_is_importable():
    result = resolve(build())
    assert result.diagnosis is None
    assert result.issues == ()
    assert result.importable is True


def test_the_sheet_diagnosis_goes_red_when_it_is_never_raised(monkeypatch):
    payload = build(counts=False, style_days=False)
    assert resolve(payload).diagnosis is not None
    _patch(monkeypatch, '_sheet_diagnosis', lambda rows: None)
    assert resolve(payload).diagnosis is None


def test_the_sheet_diagnosis_goes_red_when_it_is_raised_on_a_healthy_sheet(monkeypatch):
    payload = build()
    assert resolve(payload).diagnosis is None
    _patch(monkeypatch, '_sheet_diagnosis',
           lambda rows: grid.SheetDiagnosis('sheet_not_extended_to_last_day', 'x', len(rows), len(rows)))
    assert resolve(payload).diagnosis is not None
    assert resolve(payload).importable is False


# ---- the import gate, the share, and the single employee ------------------------------------------

_FIVE = [GridEmployee(1, '1', 'سامح', date(2025, 1, 1)),
         GridEmployee(2, '2', 'حسام', date(2025, 1, 1)),
         GridEmployee(3, '3', 'رانيا', date(2025, 1, 1)),
         GridEmployee(4, '4', 'سعاد', date(2025, 1, 1)),
         GridEmployee(5, '5', 'كريم', date(2025, 1, 1))]

def test_a_row_that_is_missing_evidence_blocks_the_import_even_without_a_sheet_diagnosis():
    """The gate the whole reader exists for: a day that is not evidence means nothing is imported. Here the
    defect is one row's, so there is no sheet diagnosis, and the file must still be refused."""
    result = resolve(build(short_rows=('2',)))
    assert result.diagnosis is None
    assert result.importable is False
    assert sum(row.insufficient_days for row in result.rows) == 31


def test_the_import_gate_goes_red_when_it_is_made_to_always_pass(monkeypatch):
    payload = build(short_rows=('2',))
    assert resolve(payload).importable is False
    monkeypatch.setattr(grid.MonthGridResolution, 'importable', property(lambda self: True))
    assert resolve(payload).importable is True


def test_a_row_with_one_unreadable_cell_is_not_counted_as_a_row_the_sheet_never_wrote():
    """Three rows are missing evidence and a fourth carries one unreadable cell beside its missing days: that
    row is not a row the sheet never wrote, and counting it would tip a sheet of five rows to four in five."""
    rows = [('1', 'سامح', {}), ('2', 'حسام', {}), ('3', 'رانيا', {}), ('4', 'سعاد', {}),
            ('5', 'كريم', {1: 'A'})]
    result = resolve(build(rows=rows, short_rows=('1', '2', '3', '4'), overrides={('4', 7): 'X'}),
                     employees=_FIVE)
    assert result.diagnosis is None
    assert result.importable is False


def test_the_share_rule_goes_red_when_one_missing_day_counts_as_a_missing_row(monkeypatch):
    rows = [('1', 'سامح', {}), ('2', 'حسام', {}), ('3', 'رانيا', {}), ('4', 'سعاد', {}),
            ('5', 'كريم', {1: 'A'})]
    payload = build(rows=rows, short_rows=('1', '2', '3', '4'), overrides={('4', 7): 'X'})
    assert resolve(payload, employees=_FIVE).diagnosis is None
    _patch(monkeypatch, '_row_is_all_missing_evidence',
           lambda row: any(day.reason == 'row_incomplete' for day in row.days))
    assert resolve(payload, employees=_FIVE).diagnosis is not None


def test_a_single_employee_with_a_short_row_has_no_sheet_diagnosis():
    """One employee's short row is his row's defect. A sheet-level sentence would send HR to extend a sheet
    that is fine and leave the row that is not."""
    result = resolve(build(rows=[('1', 'سامح', {1: 'A'})], short_rows=('1',)))
    assert result.diagnosis is None
    assert {day.reason for day in result.rows[0].days} == {'row_incomplete'}
    assert result.importable is False


def test_the_single_employee_rule_goes_red_when_the_row_count_is_not_checked(monkeypatch):
    payload = build(rows=[('1', 'سامح', {1: 'A'})], short_rows=('1',))
    assert resolve(payload).diagnosis is None
    _patch(monkeypatch, '_sheet_defect_share', lambda incomplete, total: incomplete / total >= 0.8)
    assert resolve(payload).diagnosis is not None


# ---- a day outside service is known, not unknown: it must not block a month ----------------------

_HIRE = [GridEmployee(1, '1', 'سامح', date(2025, 1, 1)),
         GridEmployee(2, '2', 'هند', date(2026, 12, 15))]


def test_a_mid_month_hire_does_not_block_the_import():
    """The 2026 data hires and leaves mid-month. A day before hiring is settled by the register, not guessed
    from the sheet, so it is no work and it blocks nothing: blocking would make every such month
    unimportable."""
    from app import i18n
    from app.attendance_grid_texts import TRIPLES
    payload = build(rows=[('1', 'سامح', {1: 'W'}), ('2', 'هند', {})])
    result = resolve(payload, employees=_HIRE)
    hired = result.rows[1]
    assert hired.outside_service_days == 14
    assert {day.reason for day in hired.days[:14]} == {'outside_service'}
    assert all(not day.is_work and not day.blocks_import for day in hired.days[:14])
    assert hired.worked_days == 17
    assert result.importable is True
    assert (result.outside_service_employees, result.outside_service_days) == (1, 14)
    summary = 'موظفون برّه فترة الخدمة جزء من الشهر'
    assert (summary, i18n.EN[summary], i18n.ZH[summary]) in TRIPLES


def test_the_same_sheet_with_one_row_that_is_missing_evidence_is_not_importable():
    payload = build(rows=[('1', 'سامح', {1: 'W'}), ('2', 'هند', {})], short_rows=('2',))
    result = resolve(payload, employees=_HIRE)
    assert result.importable is False


def test_the_import_gate_goes_red_when_a_day_outside_service_blocks_it(monkeypatch):
    payload = build(rows=[('1', 'سامح', {1: 'W'}), ('2', 'هند', {})])
    assert resolve(payload, employees=_HIRE).importable is True
    monkeypatch.setattr(grid.DayOutcome, 'blocks_import', property(lambda self: self.status != 'worked'))
    assert resolve(payload, employees=_HIRE).importable is False


def test_the_import_gate_goes_red_when_missing_evidence_stops_blocking(monkeypatch):
    payload = build(rows=[('1', 'سامح', {1: 'W'}), ('2', 'هند', {})], short_rows=('2',))
    assert resolve(payload, employees=_HIRE).importable is False
    monkeypatch.setattr(grid.DayOutcome, 'blocks_import', property(lambda self: False))
    assert resolve(payload, employees=_HIRE).importable is True


def test_a_letter_on_a_day_outside_service_is_a_review_not_a_settled_day():
    """A day the register says he was not employed, carrying leave or a rest letter: two sources disagree,
    and that one is worth HR's eyes, so it blocks."""
    payload = build(rows=[('1', 'سامح', {1: 'W'}), ('2', 'هند', {3: 'A'})])
    result = resolve(payload, employees=_HIRE)
    day = result.rows[1].days[2]
    assert day.status == 'insufficient' and day.reason == 'outside_service_with_code'
    assert day.blocks_import is True
    assert result.importable is False


# ---- a hole inside the row, and an employee with no hire date --------------------------------------

def test_a_hole_in_the_middle_of_a_row_is_not_eleven_working_days():
    """Days 10..20 never written, a letter at day 31: the row reached the last column and its hole used to
    read as eleven working days. A cell the sheet does not carry is not a blank cell."""
    payload = build(rows=[('1', 'سامح', {31: 'W'})], holes={('1', day) for day in range(10, 21)})
    result = resolve(payload)
    row = result.rows[0]
    assert row.worked_days == 0
    assert {day.reason for day in row.days} == {'row_incomplete'}
    assert result.importable is False


def test_the_row_rule_still_reads_a_contiguous_row_of_real_blank_cells_as_work():
    payload = build(rows=[('1', 'سامح', {31: 'W'})])
    result = resolve(payload)
    assert result.rows[0].worked_days == 30
    assert result.importable is True


def test_the_hole_rule_goes_red_when_only_the_last_cell_is_checked(monkeypatch):
    payload = build(rows=[('1', 'سامح', {31: 'W'})], holes={('1', day) for day in range(10, 21)})
    assert resolve(payload).rows[0].worked_days == 0
    _patch(monkeypatch, '_row_carries_day_block', lambda row: row.day_present[-1])
    assert resolve(payload).rows[0].worked_days == 30


def test_an_employee_without_a_hire_date_settles_no_day_and_blocks_the_import():
    """No hire date in the register is missing evidence, not an employee inside service: nothing about his
    month can be settled as work."""
    employees = [GridEmployee(1, '1', 'سامح', None)]
    result = resolve(build(rows=[('1', 'سامح', {1: 'A'})]), employees=employees)
    row = result.rows[0]
    assert row.worked_days == 0
    assert {day.reason for day in row.days} == {'hire_date_unknown'}
    assert result.importable is False


def test_the_hire_date_rule_goes_red_when_an_unknown_hire_date_counts_as_inside_service(monkeypatch):
    employees = [GridEmployee(1, '1', 'سامح', None)]
    payload = build(rows=[('1', 'سامح', {1: 'A'})])
    assert resolve(payload, employees=employees).importable is False
    _patch(monkeypatch, '_hire_date_known', lambda employee: True)
    assert resolve(payload, employees=employees).rows[0].worked_days == 30
    assert resolve(payload, employees=employees).importable is True

"""U2: weekly empty schedule workbook. Real migrated DB, rolled back, synthetic data."""
from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Department, Employee, LeaveType
from app.schedule_workbook import (MANIFEST_SHEET, SCHEDULE_SHEET, _reference_text, build_empty_week_workbook,
                                   read_week_manifest, _reference_text)

SAT = date(2026, 12, 5)


def _employee(db, department, code, name, status='active'):
    employee = Employee(code=code, full_name=name, department_id=department.id, position='Staff',
                        hire_date=date(2024, 1, 1), basic_salary=1000, daily_hours=8, status=status)
    db.add(employee)
    db.flush()
    return employee


@pytest.fixture
def ctx():
    with SessionLocal() as db:
        try:
            # The database may already hold these departments (the schedule screen tests create them too), and
            # uq_departments_name refuses a second insert, so take the existing row when there is one.
            def _department(name):
                row = db.scalar(select(Department).where(Department.name == name))
                if row is None:
                    row = Department(name=name, name_en=name)
                    db.add(row)
                    db.flush()
                return row

            housekeeping = _department('Housekeeping')
            security = _department('Security')
            management = _department('Management')
            e10 = _employee(db, housekeeping, 'W10', 'موظف عشرة')
            e9 = _employee(db, housekeeping, 'W9', 'موظف تسعة')
            _employee(db, housekeeping, 'W11', 'خارج الخدمة', status='terminated')
            _employee(db, security, 'W20', 'أمن')
            yield db, housekeeping, security, management, e9, e10
        finally:
            db.rollback()


def _open(payload):
    return load_workbook(BytesIO(payload))


def test_right_employees_in_code_order(ctx):
    db, hk, _s, _m, e9, e10 = ctx
    ws = _open(build_empty_week_workbook(db, hk.id, SAT, export_id=1))[SCHEDULE_SHEET]
    assert [ws.cell(r, 1).value for r in (7, 8)] == ['W9', 'W10']
    assert ws.cell(9, 1).value in (None, '')  # terminated and other departments are absent
    assert ws.cell(7, 2).value == 'موظف تسعة'


def test_seven_dates_saturday_to_friday_with_weekdays(ctx):
    db, hk, *_ = ctx
    ws = _open(build_empty_week_workbook(db, hk.id, SAT, export_id=1))[SCHEDULE_SHEET]
    assert [ws.cell(6, c).value for c in range(3, 10)] == [
        '2026-12-05', '2026-12-06', '2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11']
    assert [ws.cell(5, c).value for c in range(3, 10)] == [
        'السبت', 'الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة']
    assert ws.cell(5, 10).value is None
    assert all(ws.cell(7, c).value is None for c in range(3, 10))  # empty


@pytest.mark.parametrize('start', [date(2026, 12, 4), date(2026, 12, 6), date(2026, 12, 7)])
def test_week_must_start_on_saturday(ctx, start):
    db, hk, *_ = ctx
    with pytest.raises(ValueError):
        build_empty_week_workbook(db, hk.id, start, export_id=1)


def test_only_housekeeping_and_reception(ctx):
    db, hk, security, management, *_ = ctx
    for department in (security, management):
        with pytest.raises(ValueError):
            build_empty_week_workbook(db, department.id, SAT, export_id=1)
    with pytest.raises(ValueError):
        build_empty_week_workbook(db, 999999, SAT, export_id=1)
    reception = Department(name='Reception')
    db.add(reception)
    db.flush()
    _employee(db, reception, 'R1', 'استقبال')
    assert build_empty_week_workbook(db, reception.id, SAT, export_id=1)


def test_manifest_round_trip_and_tamper(ctx):
    db, hk, _s, _m, e9, e10 = ctx
    payload = build_empty_week_workbook(db, hk.id, SAT, export_id=123)
    manifest = read_week_manifest(payload)
    assert (manifest.export_id, manifest.department_id, manifest.department, manifest.week_start) == (
        123, hk.id, 'Housekeeping', SAT)
    assert manifest.employee_ids == (e9.id, e10.id)
    wb = _open(payload)
    assert wb[MANIFEST_SHEET].sheet_state == 'veryHidden'
    assert [w.title for w in wb if w.sheet_state != 'visible'] == [MANIFEST_SHEET]  # exactly one hidden sheet
    import json
    assert json.loads(wb[MANIFEST_SHEET]['A1'].value)['first_employee_row'] == 7
    assert json.loads(wb[MANIFEST_SHEET]['A1'].value)['first_date_column'] == 3
    assert '123' in wb[SCHEDULE_SHEET].cell(4, 1).value and wb[SCHEDULE_SHEET].cell(4, 1).value == _reference_text(123)
    # changed employee list is refused
    import json as _j; m = _j.loads(wb[MANIFEST_SHEET]['A1'].value); m['employee_ids'] = [1, 2, 3]; wb[MANIFEST_SHEET]['A1'] = _j.dumps(m)
    out = BytesIO(); wb.save(out)
    with pytest.raises(ValueError):
        read_week_manifest(out.getvalue())
    # changed visible reference is refused
    wb = _open(payload); wb[SCHEDULE_SHEET]['A4'] = 'مرجع التصدير: other'
    out = BytesIO(); wb.save(out)
    with pytest.raises(ValueError):
        read_week_manifest(out.getvalue())
    # export_id must be an int get different references
    with pytest.raises(ValueError):
        build_empty_week_workbook(db, hk.id, SAT, export_id='x')
    # the number is never invented here: it comes from the register (SCH-1 follow-up, 9 Dec 2026)
    with pytest.raises(ValueError):
        build_empty_week_workbook(db, hk.id, SAT)


def test_protected_structure_and_only_entry_cells_unlocked(ctx):
    db, hk, *_ = ctx
    wb = _open(build_empty_week_workbook(db, hk.id, SAT, export_id=1))
    ws = wb[SCHEDULE_SHEET]
    assert ws.protection.sheet and wb.security.lockStructure
    for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
        for cell in row:
            expected_open = 7 <= cell.row <= 8 and 3 <= cell.column <= 9
            assert (not cell.protection.locked) == expected_open, cell.coordinate
    assert len(ws._images) == 1


def test_validation_lists_present_and_use_existing_leave_names(ctx):
    db, hk, *_ = ctx
    wb = _open(build_empty_week_workbook(db, hk.id, SAT, export_id=1))
    ws = wb[SCHEDULE_SHEET]
    names = [ws.cell(r, 11).value for r in range(1, 20) if ws.cell(r, 11).value]
    assert ws.column_dimensions['K'].hidden
    expected = [l.name_ar for l in db.scalars(select(LeaveType).where(LeaveType.active.is_(True)).order_by(LeaveType.id))]
    assert names == expected + ['OFF'] and len(expected) >= 6
    rules = ws.data_validations.dataValidation
    assert len(rules) == 1 and rules[0].errorStyle == 'stop' and rules[0].showErrorMessage
    assert str(rules[0].sqref) == 'C7:I8'
    assert f'$K$1:$K${len(expected) + 1}' in rules[0].formula1 and 'ISNUMBER' in rules[0].formula1


def test_inactive_leave_type_is_not_offered(ctx):
    db, hk, *_ = ctx
    leave = db.scalars(select(LeaveType).where(LeaveType.code == 'casual')).one()
    leave.active = False
    db.flush()
    w = _open(build_empty_week_workbook(db, hk.id, SAT, export_id=1))[SCHEDULE_SHEET]
    names = [w.cell(r, 11).value for r in range(1, 20)]
    assert leave.name_ar not in names

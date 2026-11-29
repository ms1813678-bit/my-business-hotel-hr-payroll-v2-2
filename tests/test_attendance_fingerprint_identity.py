"""Pins of CURRENT behavior for fingerprint identity problems in the punch review screen (read only, synthetic data):
unknown fingerprint number, two employees sharing a fingerprint number, an alias equal to another employee's code or name."""
import io
from datetime import date
from decimal import Decimal

import pytest
from openpyxl import Workbook
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.attendance_punch_review_routes import build_review_view
from app.db import SessionLocal
from app.models import Department, Employee
from tests.test_attendance_punch_review_routes import seeded  # noqa: F401


def workbook(ids):
    wb = Workbook(); ws = wb.active; ws.title = 'Att.log report'
    ws.append(['Attendance Record']); ws.append([])
    ws.append(['Att. Time', '', '2026-07-01 ~ 2026-07-31'] + [''] * 6 + ['Tabulation', '', '2026-08-02'])
    ws.append([float(d) for d in range(1, 32)])
    for ident in ids:
        ws.append(['ID:', '', ident, '', '', '', '', '', 'Name:', '', 'Nobody'])
        row = [''] * 31; row[0] = '08:0016:00'; row[1] = '09:00'
        ws.append(row)
    out = io.BytesIO(); wb.save(out)
    return out.getvalue()


def add_employee(db, department_id, code, fingerprint, name):
    db.add(Employee(code=code, full_name=name, fingerprint_id=fingerprint, department_id=department_id, position='Synthetic',
                    hire_date=date(2025, 1, 1), status='active', basic_salary=Decimal(1), daily_hours=Decimal(8)))
    db.flush()


@pytest.fixture()
def extra(seeded):  # noqa: F811
    yield seeded
    with SessionLocal.begin() as db:
        db.execute(delete(Employee).where(Employee.code.like('SYN-ID-%')))


def view(raw):
    with SessionLocal() as db:
        return build_review_view(raw, 'att.xlsx', db)


def test_unknown_fingerprint_number_is_counted_as_unmatched_and_creates_no_card(extra):
    known = view(workbook(['7']))
    both = view(workbook(['7', '99999']))
    assert both['unmatched'] == known['unmatched'] + 3          # the 3 punches of the unknown number are counted, never dropped silently
    assert both['total_days'] == known['total_days']            # and no day or card is invented for it
    assert [c['employee_code'] for c in both['cards']] == [c['employee_code'] for c in known['cards']]


def test_two_employees_cannot_share_a_fingerprint_number_the_database_refuses(extra):
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as db:
            add_employee(db, extra, 'SYN-ID-A', 'F-500', 'Synthetic IdA')
            add_employee(db, extra, 'SYN-ID-B', 'F-500', 'Synthetic IdB')


def test_an_alias_equal_to_another_employees_code_blocks_the_whole_review(extra):
    # CURRENT: one clash anywhere refuses the whole upload (ValueError ambiguous_employees), for every employee.
    with SessionLocal.begin() as db:
        add_employee(db, extra, 'SYN-ID-A', 'SYN-ID-B', 'Synthetic IdA')
        add_employee(db, extra, 'SYN-ID-B', 'F-501', 'Synthetic IdB')
    with pytest.raises(ValueError, match='ambiguous_employees'):
        view(workbook(['7']))


def test_two_employees_with_the_same_full_name_no_longer_block_the_review(extra):
    # Mo, 29 Nov 2026 9:13:53 (answer 1): a shared name is not a reason to refuse the whole upload. See test_attendance_name_clash.py.
    with SessionLocal.begin() as db:
        add_employee(db, extra, 'SYN-ID-A', 'F-502', 'Synthetic Same Name')
        add_employee(db, extra, 'SYN-ID-B', 'F-503', 'Synthetic Same Name')
    assert view(workbook(['7']))['total_days'] > 0


def test_the_clash_is_gone_once_the_second_employee_is_removed(extra):
    with SessionLocal.begin() as db:
        add_employee(db, extra, 'SYN-ID-A', 'F-504', 'Synthetic Same Name')
    assert view(workbook(['7']))['total_days'] > 0

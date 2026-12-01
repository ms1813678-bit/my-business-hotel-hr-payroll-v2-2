"""3-way comparison, piece 1: system-side facts on the comparison, evidence only.

The stored department/fingerprint comparison gains the system's own records per
employee-day (confirmed leave records covering the day, and the day's register
entry) so HR sees all three sources side by side. No match/mismatch verdict is
computed or stored; the consistency rule is a pending owner question. Nothing
here registers attendance, leave, balances or payroll.
"""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.department_system_evidence import (
    EVIDENCE_VERSION,
    MAX_RECORDS_PER_DAY,
    attach_system_facts,
    collect_system_day_facts,
)
from app.models import Department, Employee, LeaveRecord, LeaveRegisterEntry, LeaveType
from tests.test_department_workbook_store import context  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
D = date(2026, 11, 3)
E = date(2026, 11, 4)


def day_entry(emp, d):
    return {'employee_id': emp, 'date': d.isoformat(), 'department_code': 'P',
            'sheet': 'Daily', 'cell': 'B2', 'state': 'presence_needs_shift_direction_review',
            'issues': [], 'punches': [], 'unreadable': []}


def record(rid=7, code='sick', start=D, end=E, charged='2', certificate=None):
    return {'record_id': rid, 'leave_type_code': code, 'start_date': start.isoformat(),
            'end_date': end.isoformat(), 'charged_days': charged, 'certificate_attached': certificate}


def facts(emp=1, day=D, records=(record(),), register=None):
    return {(emp, day): {'confirmed_leave_records': tuple(records), 'register_entry': register}}


def register(code='S', source='reviewed-return', revision=1, record_id=None):
    return {'code': code, 'source': source, 'revision': revision, 'leave_record_id': record_id}


def test_days_without_system_facts_get_empty_defaults():
    out = attach_system_facts([day_entry(1, D)], {})
    assert out[0]['system'] == {'confirmed_leave_records': [], 'register_entry': None}


def test_facts_land_on_their_day_only_and_serialize_canonically():
    entries = [day_entry(1, D), day_entry(1, E), day_entry(2, D)]
    out = attach_system_facts(entries, facts())
    assert [r['record_id'] for r in out[0]['system']['confirmed_leave_records']] == [7]
    assert out[1]['system']['confirmed_leave_records'] == [] and out[2]['system']['confirmed_leave_records'] == []
    again = attach_system_facts(entries, {(1, D): {'register_entry': None,
        'confirmed_leave_records': (record(),)}})
    assert json.dumps(out, sort_keys=True) == json.dumps(again, sort_keys=True)


def test_orphan_facts_without_a_comparison_day_refuse():
    with pytest.raises(ValueError):
        attach_system_facts([day_entry(1, D)], facts(emp=9))
    with pytest.raises(ValueError):
        attach_system_facts([day_entry(1, D)], facts(day=E))


@pytest.mark.parametrize('bad', [
    {'record_id': True},                                # bool is not an int identity
    {'record_id': 0},
    {'leave_type_code': ''},
    {'leave_type_code': 'x' * 41},
    {'start_date': '2026-11-40'},
    {'start_date': '2026-11-05', 'end_date': '2026-11-04'},   # end before start
    {'start_date': '2026-11-04', 'end_date': '2026-11-05'},   # record not covering the day
    {'charged_days': '0'},
    {'charged_days': '1.2.3'},
    {'certificate_attached': 'yes'},
    {'extra_key': 1},
])
def test_malformed_record_facts_refuse(bad):
    entry = {**record(), **bad}
    with pytest.raises(ValueError):
        attach_system_facts([day_entry(1, D)], facts(records=(entry,)))


@pytest.mark.parametrize('bad_register', [
    {'code': 'X'}, {'code': 'P'},                       # P is not a register code
    {'source': ''}, {'source': ' padded'}, {'source': 'x' * 81},
    {'revision': 0}, {'revision': True},
    {'leave_record_id': 0}, {'extra': 1},
])
def test_malformed_register_facts_refuse(bad_register):
    with pytest.raises(ValueError):
        attach_system_facts([day_entry(1, D)], facts(register={**register(), **bad_register}))


def test_record_limit_per_day_is_bounded():
    many = tuple({**record(), 'record_id': i + 1} for i in range(MAX_RECORDS_PER_DAY + 1))
    with pytest.raises(ValueError):
        attach_system_facts([day_entry(1, D)], facts(records=many))
    ok = tuple({**record(), 'record_id': i + 1} for i in range(MAX_RECORDS_PER_DAY))
    out = attach_system_facts([day_entry(1, D)], facts(records=ok))
    assert len(out[0]['system']['confirmed_leave_records']) == MAX_RECORDS_PER_DAY


def test_module_has_no_verdict_and_no_writes():
    src = (ROOT / 'app' / 'department_system_evidence.py').read_text(encoding='utf-8')
    for word in ('db.add(', 'commit', 'flush', 'delete(', 'update('):
        assert word not in src
    for verdict in ('mismatch', 'consistent', 'auto_approve', 'auto-approve'):
        assert verdict not in src.lower()


def _employee(db):
    department = Department(name='Synthetic system evidence', active=True)
    db.add(department); db.flush()
    employee = Employee(code='SYN-SYSEV', full_name='Synthetic only', department_id=department.id,
        position='Synthetic', hire_date=date(2026, 1, 1), status='active',
        basic_salary=Decimal(1), daily_hours=Decimal(8))
    db.add(employee); db.flush()
    return employee


def _leave_type(db, code):
    kind = db.scalar(select(LeaveType).where(LeaveType.code == code))
    assert kind is not None, f'seeded leave type {code} missing'
    return kind


def test_collect_reads_confirmed_records_and_register_only(context):  # noqa: F811
    db, _account, _session, _auth, _row, _payload = context
    employee = _employee(db)
    sick = _leave_type(db, 'sick')
    annual = _leave_type(db, 'annual')
    db.add(LeaveRecord(employee_id=employee.id, leave_type_id=sick.id, start_date=D, end_date=E,
        calendar_days=2, charged_days=Decimal(2), reason='Synthetic confirmed', status='confirmed',
        created_by='synthetic'))
    db.add(LeaveRecord(employee_id=employee.id, leave_type_id=annual.id, start_date=D, end_date=D,
        calendar_days=1, charged_days=Decimal(1), reason='Synthetic draft', status='draft',
        created_by='synthetic'))
    db.add(LeaveRecord(employee_id=employee.id, leave_type_id=annual.id, start_date=D, end_date=D,
        calendar_days=1, charged_days=Decimal(1), reason='Synthetic cancelled', status='cancelled',
        created_by='synthetic'))
    db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=E, code='S',
        source='reviewed-return', recorded_by='synthetic', revision=1))
    db.flush()
    found = collect_system_day_facts(db, days=[(employee.id, D), (employee.id, E), (employee.id, E + __import__('datetime').timedelta(days=1))])
    assert set(found) == {(employee.id, D), (employee.id, E)}
    assert [r['leave_type_code'] for r in found[employee.id, D]['confirmed_leave_records']] == ['sick']
    assert found[employee.id, D]['register_entry'] is None
    assert found[employee.id, E]['register_entry']['code'] == 'S'
    assert found[employee.id, E]['register_entry']['source'] == 'reviewed-return'


def test_collect_validates_keys_and_bounds(context):  # noqa: F811
    db, _account, _session, _auth, _row, _payload = context
    assert collect_system_day_facts(db, days=[]) == {}
    assert collect_system_day_facts(db, days=[(1, D), (1, D)]) == {}   # duplicate coordinates dedupe
    for bad in ([(True, D)], [(0, D)], [(1, 'not-a-date')]):
        with pytest.raises((ValueError, TypeError)):
            collect_system_day_facts(db, days=bad)


def test_comparison_evidence_version_and_readers_accept_it():
    assert EVIDENCE_VERSION == 3
    workflow = (ROOT / 'app' / 'department_fingerprint_workflow.py').read_text(encoding='utf-8')
    assert 'EVIDENCE_VERSION' in workflow and 'attach_system_facts' in workflow
    store = (ROOT / 'app' / 'shift_day_store.py').read_text(encoding='utf-8')
    assert '(2, 3)' in store or '(2,3)' in store   # older saved comparisons stay readable


def test_comparison_screen_shows_system_facts_with_translations():
    html = (ROOT / 'app' / 'templates' / 'leave_departments.html').read_text(encoding='utf-8')
    assert 'day.system' in html
    from app.i18n import EN, ZH
    for ar in ('سجل النظام', 'لا يوجد سجل نظام لهذا اليوم', 'دفتر الحركات'):
        assert ar in html
        assert EN.get(ar), f'missing EN for {ar}'
        assert ZH.get(ar), f'missing ZH for {ar}'

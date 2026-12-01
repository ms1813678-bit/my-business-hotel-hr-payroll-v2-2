"""System-side facts attached to the department/fingerprint comparison, evidence only.

The comparison screen and its stored evidence gain the system's own records for
each employee-day: confirmed leave records covering the day and the day's
register entry when one exists. This is the third source of the review
(department file, fingerprint file, system records). Facts are attached and
displayed; no day verdict is computed or stored here, no attendance or leave is
registered, and balances and payroll are untouched.
"""
import re
from datetime import date

from sqlalchemy import select

from app.models import LeaveRecord, LeaveRegisterEntry, LeaveType

EVIDENCE_VERSION = 3
MAX_DAY_KEYS = 9300
MAX_RECORDS_PER_DAY = 12
MAX_ATTACHMENTS = 200000

REGISTER_CODES = (None, '', 'U', 'A', 'S', 'H', 'W', '—')
_RECORD_KEYS = {'record_id', 'leave_type_code', 'start_date', 'end_date', 'charged_days', 'certificate_attached'}
_REGISTER_KEYS = {'code', 'source', 'revision', 'leave_record_id'}
_FACT_KEYS = {'confirmed_leave_records', 'register_entry'}
_DAY = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_DECIMAL = re.compile(r'\d+(?:\.\d+)?')


def _iso_day(value):
    if not isinstance(value, str) or _DAY.fullmatch(value) is None:
        raise ValueError('Exact ISO day text required.')
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError('Exact ISO day text required.') from exc


def _validated_record(raw, work_date):
    if not isinstance(raw, dict) or set(raw) != _RECORD_KEYS:
        raise ValueError('Exact confirmed-record fact keys required.')
    if type(raw['record_id']) is not int or raw['record_id'] < 1:
        raise ValueError('Explicit record identity required.')
    if (not isinstance(raw['leave_type_code'], str)
            or not 1 <= len(raw['leave_type_code']) <= 40):
        raise ValueError('Bounded leave type code required.')
    start, end = _iso_day(raw['start_date']), _iso_day(raw['end_date'])
    if end < start or not start <= work_date <= end:
        raise ValueError('Confirmed record must cover the compared day.')
    if (not isinstance(raw['charged_days'], str) or _DECIMAL.fullmatch(raw['charged_days']) is None
            or float(raw['charged_days']) <= 0):
        raise ValueError('Positive decimal charged days required.')
    if raw['certificate_attached'] is not None and type(raw['certificate_attached']) is not bool:
        raise ValueError('Certificate evidence must be boolean or unknown.')
    return dict(raw)


def _validated_register(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != _REGISTER_KEYS:
        raise ValueError('Exact register fact keys required.')
    if raw['code'] not in REGISTER_CODES:
        raise ValueError('Explicit supported register code required.')
    if (not isinstance(raw['source'], str) or not 1 <= len(raw['source']) <= 80
            or raw['source'] != raw['source'].strip()):
        raise ValueError('Bounded register source label required.')
    if type(raw['revision']) is not int or raw['revision'] < 1:
        raise ValueError('Explicit register revision required.')
    if raw['leave_record_id'] is not None and (type(raw['leave_record_id']) is not int or raw['leave_record_id'] < 1):
        raise ValueError('Explicit linked record identity required.')
    return dict(raw)


def attach_system_facts(day_entries, facts):
    """Return new evidence day dicts carrying a 'system' facts key per day.

    day_entries: stored-evidence day dicts with int employee_id and ISO date.
    facts: {(employee_id, work_date): {'confirmed_leave_records', 'register_entry'}}.
    Every facts key must name a compared day; every record must cover its day.
    """
    if not isinstance(day_entries, list) or not isinstance(facts, dict):
        raise ValueError('Explicit day entries and facts required.')
    keys = []
    for entry in day_entries:
        if not isinstance(entry, dict) or type(entry.get('employee_id')) is not int or entry['employee_id'] < 1:
            raise ValueError('Resolved day employee identity required.')
        keys.append((entry['employee_id'], _iso_day(entry.get('date'))))
    key_set = set(keys)
    validated = {}
    for key, value in facts.items():
        if (type(key) is not tuple or len(key) != 2 or type(key[0]) is not int or key[0] < 1
                or type(key[1]) is not date):
            raise ValueError('Exact day fact coordinates required.')
        if key not in key_set:
            raise ValueError('Day facts without a compared day required.')
        if not isinstance(value, dict) or set(value) != _FACT_KEYS:
            raise ValueError('Exact day fact keys required.')
        records = value['confirmed_leave_records']
        if not isinstance(records, (tuple, list)) or len(records) > MAX_RECORDS_PER_DAY:
            raise ValueError('Bounded per-day confirmed records required.')
        validated[key] = {'confirmed_leave_records': [_validated_record(r, key[1]) for r in records],
                          'register_entry': _validated_register(value['register_entry'])}
    out = []
    for entry, key in zip(day_entries, keys):
        placed = validated.get(key)
        if placed is None:
            system = {'confirmed_leave_records': [], 'register_entry': None}
        else:
            system = {'confirmed_leave_records': [dict(r) for r in placed['confirmed_leave_records']],
                      'register_entry': dict(placed['register_entry']) if placed['register_entry'] is not None else None}
        out.append({**entry, 'system': system})
    return out


def collect_system_day_facts(db, *, days):
    """Read confirmed leave records and register entries covering the compared days.

    Returns only days that carry any fact; days without system records are
    filled by attach_system_facts. Read-only: no writes, no verdicts.
    """
    keys = set()
    for item in days:
        if (not isinstance(item, (tuple, list)) or len(item) != 2
                or type(item[0]) is not int or item[0] < 1 or type(item[1]) is not date):
            raise ValueError('Exact compared employee-day coordinates required.')
        keys.add((item[0], item[1]))
    if not keys:
        return {}
    if len(keys) > MAX_DAY_KEYS:
        raise ValueError('Bounded comparison day scope required.')
    employee_ids = sorted({employee_id for employee_id, _day in keys})
    first = min(day for _id, day in keys)
    last = max(day for _id, day in keys)
    facts = {}

    def slot(key):
        return facts.setdefault(key, {'confirmed_leave_records': [], 'register_entry': None})

    records = db.execute(
        select(LeaveRecord.id, LeaveRecord.employee_id, LeaveRecord.start_date, LeaveRecord.end_date,
               LeaveRecord.charged_days, LeaveRecord.certificate_attached, LeaveType.code)
        .join(LeaveType, LeaveType.id == LeaveRecord.leave_type_id)
        .where(LeaveRecord.employee_id.in_(employee_ids), LeaveRecord.status == 'confirmed',
               LeaveRecord.start_date <= last, LeaveRecord.end_date >= first)
        .order_by(LeaveRecord.id)
    ).all()
    attached = 0
    for record_id, employee_id, start, end, charged, certificate, type_code in records:
        for day in (day for key_id, day in keys if key_id == employee_id and start <= day <= end):
            attached += 1
            if attached > MAX_ATTACHMENTS:
                raise ValueError('Bounded system record review scope required.')
            slot((employee_id, day))['confirmed_leave_records'].append({
                'record_id': record_id, 'leave_type_code': type_code,
                'start_date': start.isoformat(), 'end_date': end.isoformat(),
                'charged_days': format(charged, 'f'), 'certificate_attached': certificate})
    rows = db.execute(
        select(LeaveRegisterEntry.employee_id, LeaveRegisterEntry.work_date, LeaveRegisterEntry.code,
               LeaveRegisterEntry.source, LeaveRegisterEntry.revision, LeaveRegisterEntry.leave_record_id)
        .where(LeaveRegisterEntry.employee_id.in_(employee_ids),
               LeaveRegisterEntry.work_date >= first, LeaveRegisterEntry.work_date <= last)
        .order_by(LeaveRegisterEntry.id)
    ).all()
    for employee_id, work_date, code, source, revision, record_id in rows:
        key = (employee_id, work_date)
        if key in keys:
            slot(key)['register_entry'] = {'code': code, 'source': source, 'revision': revision,
                                           'leave_record_id': record_id}
    return facts

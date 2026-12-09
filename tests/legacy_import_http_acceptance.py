"""Actual normal database HTTP legacy workbook review: bytes preserved, import disabled."""
from calendar import monthrange
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main
from app.db import SessionLocal
from app.models import LeaveBalanceTransaction, LeaveRegisterEntry
from app.security import hash_password
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_shift_day_http import token

PASSWORD = 'Synthetic-Legacy-Only-1500!'


def synthetic_workbook(code, name):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = 'Employee_List'
    ws.append(['Reception department legacy register', None, None])
    ws.append(['ID', 'Name', 'Hiring Date'])
    ws.append([code, name, '01/01/2025'])
    for month in range(1, 13):
        ms = wb.create_sheet(f'{["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"][month-1]}')
        ms.cell(1, 1).value = f'Reception 2025 month {month}'
        days = monthrange(2025, month)[1]
        ms.cell(2, 1).value = 'ID'
        ms.cell(2, 2).value = 'Name'
        for d in range(1, days + 1):
            ms.cell(2, d + 2).value = d
        ms.cell(3, 1).value = code
        ms.cell(3, 2).value = name
        ms.cell(3, 3).value = 'P'      # day 1: present mark
        # day 2 blank: unrecorded, not absence
        ms.cell(3, 5).value = 'ZZ'     # day 3: unknown code, needs settlement
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def test_real_legacy_import_review_http_readonly(history_context, monkeypatch):
    db, actor, auth, fact = history_context
    from app.models import Employee
    employee = db.get(Employee, fact.employee_id)
    actor.password_hash = hash_password(PASSWORD)
    db.flush()
    username = actor.username
    db.commit()
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    payload = synthetic_workbook(employee.code, employee.full_name)
    digest = sha256(payload).hexdigest()
    preserved = Path('var') / 'legacy_leave_evidence' / (digest + '.xlsx')
    with SessionLocal() as check:
        before = (check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)),
                  check.scalar(select(func.count()).select_from(LeaveRegisterEntry)))
    try:
        with TestClient(main.app) as client:
            assert client.get('/leave/legacy-import').status_code in (401, 403)
            assert client.post('/login', data=dict(csrf_token=token(client.get('/login')),
                               username=username, password=PASSWORD),
                               follow_redirects=False).status_code == 303
            assert client.get('/leave/legacy-import').status_code == 200
            page = client.post('/leave/legacy-import',
                data={'csrf_token': token(client.get('/leave/legacy-import')), 'year': '2025'},
                files={'file': ('legacy-2025.xlsx', payload,
                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
            assert page.status_code == 200, page.text[:250]
            assert page.headers['cache-control'] == 'no-store'
            # Original preserved byte-exact before the review renders.
            assert 'الأصل محفوظ' in page.text
            assert preserved.exists() and sha256(preserved.read_bytes()).hexdigest() == digest
            # Exact identity match, no guessing.
            assert 'مطابق' in page.text
            # Unknown day code surfaces; the import control stays disabled.
            assert 'كود يوم غير معروف' in page.text
            assert 'استيراد (معطّل)' in page.text
            # Wrong year rejected by the parser as unconfirmed source year? No: year
            # is explicit form input; an unreadable file is a rendered 400.
            bad = client.post('/leave/legacy-import',
                data={'csrf_token': token(client.get('/leave/legacy-import')), 'year': '2025'},
                files={'file': ('broken.xlsx', b'not-a-workbook',
                    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
            assert bad.status_code == 400
            # A refused file says what is wrong with it: the months it lacks and the sheets it really carries, and
            # which two sheets fight over one month (independent reviewer through Main, 9 Dec 2026).
            nine = _month_workbook(employee.code, employee.full_name, [1, 2, 3, 4, 5, 6, 7, 8, 9])
            refused = _upload(client, nine, 'legacy-2025-nine.xlsx')
            assert refused.status_code == 400, refused.text[:300]
            assert 'الناقص: أكتوبر، نوفمبر، ديسمبر' in refused.text
            assert 'Employee_List' in refused.text
            assert 'تعذرت قراءة ملف السجل القديم' not in refused.text
            clash_payload = _month_workbook(employee.code, employee.full_name, list(range(1, 13)),
                                            extra_sheet=(10, 'October'))
            clash = _upload(client, clash_payload, 'legacy-2025-ambiguous.xlsx')
            assert clash.status_code == 400, clash.text[:300]
            assert 'أكتر من شيت لنفس الشهر' in clash.text
            assert 'أكتوبر' in clash.text and 'Oct' in clash.text and 'October' in clash.text
            assert 'تعذرت قراءة ملف السجل القديم' not in clash.text
    finally:
        preserved.unlink(missing_ok=True)
    with SessionLocal() as check:
        # Read-only review: nothing imported, nothing posted.
        assert check.scalar(select(func.count()).select_from(LeaveBalanceTransaction)) == before[0]
        assert check.scalar(select(func.count()).select_from(LeaveRegisterEntry)) == before[1]


def _month_workbook(code, name, months, extra_sheet=None):
    """A department workbook carrying only the named months, optionally with one extra sheet."""
    from openpyxl import Workbook
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    wb = Workbook()
    ws = wb.active
    ws.title = 'Employee_List'
    ws.append(['Reception department legacy register', None, None])
    ws.append(['ID', 'Name', 'Hiring Date'])
    ws.append([code, name, '01/01/2025'])
    for month in months:
        ms = wb.create_sheet(names[month - 1])
        ms.cell(1, 1).value = f'Reception 2025 month {month}'
        days = monthrange(2025, month)[1]
        ms.cell(2, 1).value = 'ID'
        ms.cell(2, 2).value = 'Name'
        for d in range(1, days + 1):
            ms.cell(2, d + 2).value = d
        ms.cell(3, 1).value = code
        ms.cell(3, 2).value = name
        ms.cell(3, 3).value = 'P'
    if extra_sheet is not None:
        month, sheet_name = extra_sheet
        ms = wb.create_sheet(sheet_name)
        ms.cell(1, 1).value = f'Reception 2025 month {month} again'
        days = monthrange(2025, month)[1]
        ms.cell(2, 1).value = 'ID'
        ms.cell(2, 2).value = 'Name'
        for d in range(1, days + 1):
            ms.cell(2, d + 2).value = d
        ms.cell(3, 1).value = code
        ms.cell(3, 2).value = name
        ms.cell(3, 3).value = 'P'
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _upload(client, payload, filename):
    return client.post('/leave/legacy-import',
        data={'csrf_token': token(client.get('/leave/legacy-import')), 'year': '2025'},
        files={'file': (filename, payload,
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})





"""The monthly attendance register reaches the import path, and the punch importer keeps its own files.

Every workbook here is built by this file, never the owner's real sheet. The two directions run through the
same screen the person uses: a blank cell inside a real day column of a known employee inside his service is a
working day, and a short row, a truncated sheet or an unknown employee is missing evidence that is shown with
its reason and is never counted as work.

The route tests also prove the two things the wiring must not do: the monthly register is not turned into a
punch import (no batch, no daily record is written), and a punch file still reaches the punch importer
untouched. Mutations: forcing `month_grid_shape` to answer 'other' turns the register route tests red (the
punch importer refuses the file instead of the sheet screen reading it); making `build_grid_view` skip the
service period turns the outside-service test red; returning the first candidate sheet in `sheet_for_month`
instead of refusing a file that names no month turns the tab-naming tests red.
"""
import re
from datetime import date, time
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.styles import PatternFill
from sqlalchemy import delete, func, select, text

from app import main
from app.attendance_month_grid import REASONS
from app.attendance_month_grid_import import (
    MONTH_NOT_NAMED,
    SHEET_NOT_NAMED_FOR_MONTH,
    build_grid_view,
    month_grid_shape,
    sheet_for_month,
)
from app.db import SessionLocal
from app.models import (
    AdminAccount, AdminSession, AttendanceDailyRecord, AttendanceImportBatch, AttendanceMonth, AttendancePunch,
    Department, Employee, EmployeeServicePeriod,
)
from app.security import hash_password

PASSWORD = 'Synthetic-Only-Login-1102!'
CODES = ('SYN-GRID-1', 'SYN-GRID-2', 'SYN-GRID-3', 'SYN-GRID-9')
SHORT_ROW_CODE = 'SYN-GRID-2'


def workbook(sheets):
    book = Workbook()
    first = book.active
    first.title = sheets[0][0]
    for row in sheets[0][1]:
        first.append(row)
    for title, rows in sheets[1:]:
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def build(*, days=31, short_rows=(), rows=None, titles=('ديسمبر',)):
    """A synthetic monthly register: day numbers across the header, one letter or a blank per cell.

    The day cells are coloured, because the hotel colours its grid and a blank cell that is really there is
    what a working day means. A short row is never written past its cut, so its missing cells are absent, not
    blank. More than one title writes the same month into several tabs, the way the hotel's workbook carries a
    tab per month.
    """
    marks = rows if rows is not None else [('SYN-GRID-1', 'سامح', {1: 'W', 3: 'A'}),
                                           ('SYN-GRID-2', 'حسام', {2: 'H'}),
                                           ('SYN-GRID-3', 'رانيا', {})]
    head = ['كود', 'الاسم', *range(1, days + 1), 'W', 'A', 'S', 'U', 'H', 'اجمالي']
    book = Workbook()
    first = book.active
    first.title = titles[0]
    sheets = [first] + [book.create_sheet(title) for title in titles[1:]]
    for sheet in sheets:
        for row in (['M.Y. Business Hotel | حضور شهري'], [], head):
            sheet.append(row)
        for code, name, codes in marks:
            values = [code, name, *(codes.get(day) for day in range(1, days + 1)), 0, 0, 0, 0, 0, 0]
            if code in short_rows:
                values = values[:7]
            sheet.append(values)
            through = 5 if code in short_rows else days
            for day in range(1, through + 1):
                sheet.cell(sheet.max_row, 2 + day).fill = PatternFill('solid', fgColor='DDEBF7')
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def _clear_import_month(year, month):
    """Remove one calendar month's attendance import, so a rerun starts from no import at all.

    The period is the file's own range, not the first of the month: a punch report for one day carries that
    day, so the month is matched as a range.
    """
    first = date(year, month, 1)
    last = date(year, month, 28)
    while (last.month == month):
        try:
            last = last.replace(day=last.day + 1)
        except ValueError:
            break
    with SessionLocal.begin() as db:
        # The punches the punch import wrote for this file's employees hang off the batch, so they go first.
        employee_ids = [i for i, in db.execute(select(Employee.id).where(Employee.code.in_(CODES)))]
        if employee_ids:
            db.execute(delete(AttendancePunch).where(AttendancePunch.employee_id.in_(employee_ids)))
        db.execute(delete(AttendanceMonth).where(AttendanceMonth.period_start >= first,
                                                 AttendanceMonth.period_start < last))
        db.execute(delete(AttendanceImportBatch).where(AttendanceImportBatch.period_start >= first,
                                                       AttendanceImportBatch.period_start < last))


def _remove_employee_rows(db, employee_id):
    """Everything this file's uploads write about one synthetic employee, so the next run starts clean."""
    db.execute(delete(AttendancePunch).where(AttendancePunch.employee_id == employee_id))
    db.execute(delete(AttendanceDailyRecord).where(AttendanceDailyRecord.employee_id == employee_id))
    db.execute(delete(EmployeeServicePeriod).where(EmployeeServicePeriod.employee_id == employee_id))
    db.execute(delete(Employee).where(Employee.id == employee_id))


@pytest.fixture()
def seeded(monkeypatch):
    monkeypatch.setattr(main, 'send_login_alert', lambda *a, **k: None)
    monkeypatch.setattr(main, 'send_telegram_login_event', lambda *a, **k: None)
    created_department = False
    with SessionLocal.begin() as db:
        department = db.scalar(select(Department).where(Department.name == 'Synthetic month grid'))
        if department is None:
            department = Department(name='Synthetic month grid', active=True)
            db.add(department)
            db.flush()
            created_department = True
        for code, name, hire in (('SYN-GRID-1', 'سامح', date(2025, 1, 1)),
                                 ('SYN-GRID-2', 'حسام', date(2025, 1, 1)),
                                 ('SYN-GRID-3', 'رانيا', date(2026, 12, 10))):
            # A run that stopped before its teardown leaves these codes behind, and the next run would then fail
            # on a unique key instead of on the rule it measures.
            for leftover in db.scalars(select(Employee).where(Employee.code == code)).all():
                _remove_employee_rows(db, leftover.id)
            db.flush()
            db.add(Employee(code=code, full_name=name, department_id=department.id, position='Synthetic',
                            hire_date=hire, status='active', basic_salary=Decimal(1), daily_hours=Decimal(8)))
        account = db.scalar(select(AdminAccount).where(AdminAccount.username == 'syn-grid-hr'))
        if account is None:
            account = AdminAccount(username='syn-grid-hr', password_hash=hash_password(PASSWORD),
                                   role='system_admin', must_change_password=False)
            db.add(account)
        account.active = True
        db.flush()
        department_id = department.id
    yield department_id
    with SessionLocal.begin() as db:
        for employee_id in [i for i, in db.execute(select(Employee.id).where(Employee.code.in_(CODES)))]:
            _remove_employee_rows(db, employee_id)
        if created_department:
            db.execute(delete(Department).where(Department.id == department_id))
        db.execute(text("SET LOCAL session_replication_role = replica"))
        admin_ids = [i for i, in db.execute(
            select(AdminAccount.id).where(AdminAccount.username == 'syn-grid-hr'))]
        if admin_ids:
            db.execute(delete(AdminSession).where(AdminSession.admin_account_id.in_(admin_ids)))
            db.execute(delete(AdminAccount).where(AdminAccount.id.in_(admin_ids)))


def view(payload, **kwargs):
    with SessionLocal() as db:
        return build_grid_view(db, payload, source_identity='synthetic:month-grid.xlsx', **kwargs)


def employee(shown, code):
    return next(row for row in shown['employees'] if row['code'] == code)


def counts():
    with SessionLocal() as db:
        return (db.scalar(select(func.count(AttendanceImportBatch.id))),
                db.scalar(select(func.count(AttendanceDailyRecord.id))))


# ---- the direction that must read as work ---------------------------------------------------------

def test_a_blank_cell_of_a_known_employee_inside_his_service_is_a_working_day(seeded):
    shown = view(build(), year=2026, month=12)
    assert shown['verdict'] == 'importable'
    assert shown['day_count'] == 31 and shown['row_count'] == 3
    samah = employee(shown, 'SYN-GRID-1')
    assert samah['worked_days'] == 29            # 31 days less W and A
    assert samah['code_counts'] == {'W': 1, 'A': 1, 'S': 0, 'U': 0, 'H': 0}
    assert samah['review_days'] == 0
    assert shown['worked_days'] == 29 + 30 + 22  # حسام has H on day 2; رانيا only from her hire on the 10th


def test_a_mid_month_hire_is_settled_outside_service_and_blocks_nothing(seeded):
    """The hire date is in the register, so a day before it is known to be no work - not missing evidence."""
    shown = view(build(), year=2026, month=12)
    rania = employee(shown, 'SYN-GRID-3')
    assert rania['worked_days'] == 22            # days 10..31
    assert rania['outside_service_days'] == 9
    assert shown['verdict'] == 'importable' and shown['outside_service_employees'] == 1


# ---- the direction that must read as missing evidence ---------------------------------------------

def test_a_row_that_stops_before_the_last_day_column_is_missing_evidence(seeded):
    shown = view(build(short_rows=(SHORT_ROW_CODE,)), year=2026, month=12)
    husam = employee(shown, SHORT_ROW_CODE)
    assert husam['worked_days'] == 0 and husam['review_days'] == 31
    assert [group['reason'] for group in husam['review_groups']] == [REASONS['row_incomplete']]
    assert husam['review_groups'][0]['days'] == tuple(range(1, 32))
    assert shown['verdict'] == 'refused' and shown['insufficient_days'] == 31
    assert employee(shown, 'SYN-GRID-1')['worked_days'] == 29    # the complete row beside it is untouched


def test_an_employee_the_register_does_not_know_is_missing_evidence(seeded):
    shown = view(build(rows=[('SYN-GRID-9', 'شخص جديد', {})]), year=2026, month=12)
    row = shown['employees'][0]
    assert row['worked_days'] == 0 and row['review_days'] == 31
    assert {group['reason'] for group in row['review_groups']} == {REASONS['unknown_employee']}
    assert shown['verdict'] == 'refused'


def test_a_truncated_sheet_is_refused_whole_and_names_no_employee(seeded):
    shown = view(build(days=25), year=2026, month=12)
    assert shown['verdict'] == 'refused' and shown['employees'] == []
    assert shown['refusal_code'] == 'day_column_count_mismatch'
    assert shown['refusal'] == 'عدد أعمدة الأيام في الشيت مش مطابق لعدد أيام الشهر'


def test_a_month_the_caller_did_not_name_is_refused_not_guessed(seeded):
    shown = view(build(), year=None, month=None)
    assert shown['verdict'] == 'refused' and shown['refusal'] == MONTH_NOT_NAMED
    assert shown['employees'] == []


# ---- a workbook with a tab per month --------------------------------------------------------------

def test_the_tab_named_for_the_month_is_the_tab_that_is_read(seeded):
    shown = view(build(titles=('يناير', 'ديسمبر')), year=2026, month=12)
    assert shown['sheet'] == 'ديسمبر' and shown['verdict'] == 'importable'


def test_a_tab_named_for_another_year_is_not_the_month_asked_for(seeded):
    shown = view(build(titles=('ديسمبر 2025', 'نسخة')), year=2026, month=12)
    assert shown['verdict'] == 'refused' and shown['refusal'] == SHEET_NOT_NAMED_FOR_MONTH
    assert set(shown['issues']) == {'ديسمبر 2025', 'نسخة'}


def test_sheet_for_month_refuses_two_tabs_that_both_name_the_month():
    assert sheet_for_month(('ديسمبر', 'ديسمبر 2026'), 2026, 12) is None
    assert sheet_for_month(('ديسمبر 2026', 'نسخة'), 2026, 12) == 'ديسمبر 2026'
    assert sheet_for_month(('ديسمبر 2025',), 2026, 12) is None


def test_a_punch_workbook_is_not_the_monthly_register():
    punch = workbook([('Sheet1', [['AC-No.', 'Name', 'Date', 'Clock In', 'Clock Out']])])
    assert month_grid_shape(punch) == 'other'
    assert month_grid_shape(b'not a workbook') == 'other'
    assert month_grid_shape(build()) == 'grid'


# ---- the route the person uses --------------------------------------------------------------------

def token(response):
    return re.search(r'name="csrf_token" value="([^"]+)"', response.text).group(1)


def login(client):
    response = client.post('/login', data=dict(csrf_token=token(client.get('/login')),
                                               username='syn-grid-hr', password=PASSWORD),
                           follow_redirects=False)
    assert response.status_code == 303


def post_upload(client, payload, *, name='attendance.xlsx', source_type='program_report',
                year='2026', month='12'):
    page = client.get('/attendance/import')
    return client.post('/attendance/import',
                       data={'csrf_token': token(page), 'source_type': source_type,
                             'grid_year': year, 'grid_month': month},
                       files={'file': (name, payload)}, follow_redirects=False)


def test_the_upload_route_reads_the_register_and_writes_nothing(seeded):
    before = counts()
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build())
    assert response.status_code == 200
    assert 'سجل الحضور الشهري' in response.text
    assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text
    assert 'SYN-GRID-1' in response.text and 'سامح' in response.text
    assert counts() == before


def test_the_upload_route_shows_the_reason_a_short_row_is_not_work(seeded):
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(short_rows=(SHORT_ROW_CODE,)))
    assert response.status_code == 400
    assert REASONS['row_incomplete'] in response.text
    assert 'الشيت فيه أيام محتاجة دليل، ومش هتتحسب شغل' in response.text


def test_the_upload_route_asks_for_the_month_instead_of_guessing_it(seeded):
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(), year='', month='')
    assert response.status_code == 400 and MONTH_NOT_NAMED in response.text


def test_a_punch_file_still_reaches_the_punch_importer(seeded):
    """The old importer is not replaced: a punch report still becomes an import batch, as before.

    October is this test's own month. The punch path refuses a second program file for a month whose review is
    finished, so a rerun that met the previous run's month would measure that refusal instead of the import.
    """
    _clear_import_month(2026, 10)
    punch = workbook([('Sheet1', [['AC-No.', 'Name', 'Date', 'Clock In', 'Clock Out'],
                                  ['SYN-GRID-1', 'سامح', date(2026, 10, 5), time(8, 2), time(16, 5)]])])
    before = counts()
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, punch, source_type='program_report')
    notice = re.search(r'<strong>تعذر الاستيراد:</strong>\s*([^<]*)', response.text)
    assert response.status_code == 200, (notice.group(1) if notice else response.text[:300])
    assert 'استيراد الحضور والانصراف' in response.text
    assert counts()[0] == before[0] + 1
    _clear_import_month(2026, 10)


def test_a_fingerprint_report_keeps_its_own_reader_even_though_it_carries_day_numbers(seeded):
    """A fingerprint export has a row of day numbers too, and the register's reader took it (12 Dec 2026).

    The monthly register is recognised by a run of day numbers, and the Att.log fingerprint report carries exactly
    that: `Att. Time`, then 1..30. The route asked only the register's question, so a fingerprint upload went to the
    register's screen and came back 400, where it had imported before. The acceptance journey caught it at its third
    step; the suite did not, because the punch file it posted had no day-number row. The punch importer is asked
    first and its own refusal is what hands a workbook to the register.
    """
    _clear_import_month(2026, 10)
    fingerprint = workbook([('Att.log report', [
        ['Attendance Record Report'],
        ['Stat.Date:', '2026-10-01 ~ 2026-10-31'],
        ['Att. Time', None, '2026-10-01 ~ 2026-10-31'],
        list(range(1, 32)),
        ['ID:', None, 'SYN-GRID-1', None, None, None, None, None, 'Name:', None, 'سامح'],
        [None] + ['08:00 16:00'] * 31,
    ])])
    assert month_grid_shape(fingerprint) == 'grid'      # the shape alone cannot tell the two apart
    before = counts()
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, fingerprint, name='fingerprint-2026-10.xlsx', source_type='fingerprint')
    notice = re.search(r'<strong>تعذر الاستيراد:</strong>\s*([^<]*)', response.text)
    assert response.status_code == 200, (notice.group(1) if notice else response.text[:300])
    assert 'استيراد الحضور والانصراف' in response.text
    assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' not in response.text
    assert counts()[0] == before[0] + 1
    _clear_import_month(2026, 10)


@pytest.mark.parametrize('language', ('en', 'zh'))
def test_the_register_screen_is_pure_in_each_language(seeded, language):
    """The register's screen is new, and a new screen is where an Arabic-only sentence reaches the other two.

    The page is drawn by a POST, so the GET page-purity list never sees it: every sentence on it is checked here,
    in the language the reader chose, on the same upload the Arabic page is built from.
    """
    with TestClient(main.app) as client:
        login(client)
        client.cookies.set('my_hr_language', language)
        page = client.get('/attendance/import')
        response = client.post('/attendance/import',
                               data={'csrf_token': token(page), 'source_type': 'program_report',
                                     'grid_year': '2026', 'grid_month': '12'},
                               files={'file': ('attendance.xlsx', build())}, follow_redirects=False)
    assert response.status_code == 200
    # The employee names and the sheet name are the file's own data and are Arabic whatever the page language is:
    # they sit inside <bdi>, which is where the page keeps what it must not translate. Everything else is a sentence.
    sentences = re.sub(r'<bdi[^>]*>.*?</bdi>', '', response.text, flags=re.S)
    arabic = re.findall(r'[\u0600-\u06FF]+', sentences)
    assert not arabic, f"{language} page carries Arabic: {arabic[:5]}"


def test_a_single_tab_named_another_month_is_refused(seeded):
    """One tab, and its own name says January: it was read silently as December and January's numbers were counted.

    The month comes from the caller, and the module's documentation says a tab that names another month is not the
    month asked for. That rule only ran when several tabs made the reader ask which one, so the commonest case - a
    workbook with one tab - was never checked at all (12 Dec 2026).
    """
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(titles=('يناير 2026',)), year='2026', month='12')
    assert response.status_code == 400
    assert 'اسم الشيت بيقول شهر أو سنة غير اللي اخترته' in response.text
    assert 'يناير 2026' in response.text
    assert 'سجل الحضور الشهري' in response.text


def test_a_single_tab_named_another_year_is_refused(seeded):
    """January of last year is not this December either, and the year is what would slip."""
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(titles=('يناير 2025',)), year='2026', month='12')
    assert response.status_code == 400
    assert 'اسم الشيت بيقول شهر أو سنة غير اللي اخترته' in response.text
    assert 'يناير 2025' in response.text


def test_a_single_tab_named_the_month_asked_for_is_read(seeded):
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(titles=('ديسمبر 2026',)), year='2026', month='12')
    assert response.status_code == 200
    assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text


def test_a_single_tab_with_no_month_in_its_name_is_read(seeded):
    """A tab called Sheet1 says nothing about the month, and silence is not a refusal: the caller stated it."""
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(titles=('Sheet1',)), year='2026', month='12')
    assert response.status_code == 200
    assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text


def test_a_single_tab_named_by_a_numbered_month_is_refused_when_it_is_another_month(seeded):
    """A tab called «10-2026» is October, and it was read as November (13 Dec 2026).

    The refusal checked month names only, so a numbered month said nothing, the year matched, and October's numbers
    were counted on November. The name states the month as plainly as «أكتوبر» does.
    """
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(days=30, titles=('10-2026',)), year='2026', month='11')
    assert response.status_code == 400
    assert 'اسم الشيت بيقول شهر أو سنة غير اللي اخترته' in response.text
    assert '10-2026' in response.text


def test_a_single_tab_named_by_the_numbered_month_asked_for_is_read(seeded):
    for title in ('11-2026', '2026-11', '11.2026'):
        with TestClient(main.app) as client:
            login(client)
            response = post_upload(client, build(days=30, titles=(title,)), year='2026', month='11')
        assert response.status_code == 200, title
        assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text, title


def test_a_numbered_month_in_another_year_is_refused(seeded):
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(days=30, titles=('11-2025',)), year='2026', month='11')
    assert response.status_code == 400
    assert 'اسم الشيت بيقول شهر أو سنة غير اللي اخترته' in response.text


def test_a_workbook_with_one_tab_per_numbered_month_reads_the_month_asked_for(seeded):
    """Several tabs, each named by its number: the tab for the month asked for is the one read, not the first."""
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(days=30, titles=('10-2026', '11-2026')), year='2026', month='11')
    assert response.status_code == 200
    assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text
    assert '11-2026' in response.text


def test_a_numbered_period_with_one_space_is_read_as_that_month(seeded):
    """«10 2026» is a period written with a space, and it was read as the chosen month (13 Dec 2026)."""
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(days=30, titles=('10 2026',)), year='2026', month='11')
    assert response.status_code == 400
    assert 'اسم الشيت بيقول شهر أو سنة غير اللي اخترته' in response.text


def test_a_numbered_period_with_one_space_for_the_month_asked_for_is_read(seeded):
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(days=30, titles=('11 2026',)), year='2026', month='11')
    assert response.status_code == 200
    assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text


def test_a_tab_name_that_glues_a_word_to_the_number_is_not_a_month(seeded):
    """«Sheet1 2026» is a sheet number and a year, not January: a space must not turn a neutral name into a month."""
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(days=30, titles=('Sheet1 2026',)), year='2026', month='11')
    assert response.status_code == 200
    assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text


def test_two_tabs_that_both_name_the_month_asked_for_say_so(seeded):
    """The refusal was right and its sentence was not: it said no tab matched while two did (13 Dec 2026)."""
    with TestClient(main.app) as client:
        login(client)
        response = post_upload(client, build(days=30, titles=('11-2026', '11.2026')), year='2026', month='11')
    assert response.status_code == 400
    assert 'أكتر من تاب اسمه الشهر اللي اخترته' in response.text
    assert 'مفيش شيت باسم الشهر اللي اخترته' not in response.text


def test_a_sheet_number_and_a_year_in_the_name_are_not_a_month(seeded):
    """«Sheet 1 2026» and «أسبوع 12 2026» are numbering, not January or December (13 Dec 2026).

    The spaced period was read anywhere in the name, so a sheet number or a week number beside a year became a month
    and the upload was refused as the wrong month. A space now counts only when the whole name is the two numbers.
    """
    for title in ('Sheet 1 2026', 'أسبوع 12 2026', 'Week 12 2026'):
        with TestClient(main.app) as client:
            login(client)
            response = post_upload(client, build(days=30, titles=(title,)), year='2026', month='11')
        assert response.status_code == 200, title
        assert 'الشيت مقروء، وكل يوم في الشهر محسوب حرف أو يوم شغل' in response.text, title

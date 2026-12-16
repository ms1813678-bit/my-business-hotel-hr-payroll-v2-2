"""The salary certificate's review page names the source month in the page's own language, and its label travels alone.

Both defects were found by a third-party reviewer on 10 Dec 2026, and nothing in the suite covered either:

1. The month was the payroll row's ISO date printed raw (`2026-12-01`) in every language, because the template ran
   `source.month|fmt_m` over a string the filter cannot parse.
2. «مصدر الراتب» and its ": " sat in the same text node as the value, so the translator saw one Arabic sentence and
   left the whole thing Arabic on the English and Chinese pages.

The page's language is what decides the month, not `language_of`: that folds Chinese into the Arabic printed sheet, so
a Chinese page would print «ديسمبر 2026». Synthetic data only.
"""
import re
import uuid
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main as main
import app.salary_certificate_routes as certificate_routes
from app.csrf import csrf_protect
from app.db import Base
from app.models import AdminAccount, Department, Employee, PayrollItem, PayrollRun
from app.month_labels import month_label as _source_month_label

MONTHS = {'ar': 'ديسمبر 2026', 'en': 'December 2026', 'zh': '2026年12月'}
ARABIC = re.compile(r'[\u0600-\u06ff]')


def test_the_month_is_written_the_way_the_page_writes_a_month():
    for language, expected in MONTHS.items():
        assert _source_month_label('2026-12-01', language) == expected
        assert _source_month_label(date(2026, 12, 1), language) == expected
        # A row that carries a timestamp, not a bare date.
        assert _source_month_label('2026-12-01T00:00:00', language) == expected


def test_a_month_that_cannot_be_read_is_refused_rather_than_printed_or_blanked():
    """10 Dec 2026: a value that is not a month is refused, not answered with an empty cell.

    This used to pin the blank: the filter returned "" for anything it could not read, which kept the raw ISO date off
    the page but left a hole where a month belongs, and taught the guard to accept the name. The absence of a month
    (`None`, `""`) still draws nothing, because that is a certificate with no source month and not a bad value.
    """
    import pytest

    assert _source_month_label(None, 'ar') == ''
    assert _source_month_label('', 'ar') == ''
    for value in ('ديسمبر', '2026-13-01', 'not a date', Decimal('4400')):
        with pytest.raises(ValueError):
            _source_month_label(value, 'ar')


@pytest.fixture()
def page(monkeypatch):
    """The review page for one employee with a closed November run, in the language asked for."""
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(certificate_routes, 'SessionLocal', factory)
    main.app.dependency_overrides[certificate_routes.require_staff_write] = lambda: AdminAccount(
        username='reviewer', active=True)
    main.app.dependency_overrides[csrf_protect] = lambda: None
    with factory() as db:
        department = Department(name='الاستقبال', name_en='Reception', active=True)
        db.add(department)
        db.flush()
        employee = Employee(code='MY-CERT-0001', full_name='عبد الرحمن محمود السيد', full_name_latin='Abdelrahman Mahmoud Elsayed',
                            department_id=department.id, position='موظف استقبال', position_en='Receptionist',
                            hire_date=date(2025, 1, 1), status='active', basic_salary=Decimal('6000'),
                            daily_hours=Decimal('8'), sync_uid=str(uuid.uuid4()))
        db.add(employee)
        db.flush()
        run = PayrollRun(period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), pay_date=date(2026, 12, 5),
                         status='approved', created_by='reviewer')
        db.add(run)
        db.flush()
        db.add(PayrollItem(payroll_run_id=run.id, employee_id=employee.id, employee_code_snapshot=employee.code,
                           employee_name_snapshot=employee.full_name,
                           employee_name_latin_snapshot=employee.full_name_latin,
                           department_name_snapshot=department.name, department_name_en_snapshot=department.name_en,
                           position_snapshot=employee.position, position_en_snapshot=employee.position_en,
                           salary_basis=Decimal('6000'), base_salary=Decimal('6000'), daily_hours=Decimal('8'),
                           attendance_bonus=Decimal('300'), overtime_hours=Decimal('4'),
                           overtime_amount=Decimal('100'), absence_days=Decimal('1'),
                           absence_deduction=Decimal('200'), insurance_share=Decimal('150'),
                           net_pay=Decimal('6050')))
        db.commit()
        employee_id = employee.id

    def fetch(language):
        client = TestClient(main.app)
        if language != 'ar':
            client.cookies.set('my_hr_language', language)
        with client:
            response = client.get('/forms/salary-certificate', params={'employee_id': employee_id})
        assert response.status_code == 200
        return response.text

    try:
        yield fetch
    finally:
        main.app.dependency_overrides.clear()


def test_each_language_prints_the_month_and_never_the_iso_date(page):
    for language, expected in MONTHS.items():
        html = page(language)
        assert expected in html, language
        assert '2026-12-01' not in html, language
        # The Arabic month is the Arabic page's own; on the other two it means the label stayed Arabic.
        assert ('ديسمبر' in html) is (language == 'ar'), language


def test_the_source_label_is_not_glued_to_its_value(page):
    """One Arabic sentence cannot be translated, so the label and the value are separate nodes and both travel."""
    for language, expected in (('en', 'From the salary history'), ('zh', '来自工资历史')):
        html = page(language)
        notice = next(line for line in html.splitlines() if 'salary source' in line.lower() or '工资来源' in line)
        assert expected in notice, language
        assert not ARABIC.search(notice), (language, notice)


def test_the_issue_buttons_are_usable_without_javascript(page):
    """The issue buttons started disabled and only JavaScript could enable them, so with no JavaScript the certificate
    could not be issued at all (review D5, 16 Dec 2026). The required confirmation and the server's own check remain.
    This reads the rendered page rather than the template's text."""
    import re

    html = page('ar')
    buttons = re.findall(r'<button[^>]*class="issue-button"[^>]*>', html)
    assert buttons, "the review page carries no issue button"
    for button in buttons:
        assert 'disabled' not in button, button

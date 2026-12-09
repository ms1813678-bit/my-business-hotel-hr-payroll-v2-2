"""Runs inside its own migrated database: a blocked late-year row says which rule blocked it.

Seeded here, not read from anywhere: one department, one employee hired in the earning year whose service covers it while
the attendance register says nothing, one HR account. The screen must show that employee's row blocked with the sentence
for the register evidence, not the generic badge.
"""
import os
import re

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import main
from app.db import SessionLocal
from app.models import AdminAccount, Department, Employee, EmployeeServicePeriod
from app.security import hash_password

PW = 'Late-Year-Acceptance-Pass-123!'
GENERIC = 'أيام غير محسومة أو أدلة ناقصة'
EVIDENCE = 'في أيام حضور غير محسومة أو متعارضة للموظف ده'


def test_a_blocked_late_year_row_names_its_cause():
    with SessionLocal.begin() as db:
        if db.scalar(select(AdminAccount).where(AdminAccount.username == 'late-year-hr')) is None:
            db.add(AdminAccount(username='late-year-hr', password_hash=hash_password(PW), role='system_admin',
                active=True, must_change_password=False))
        if db.scalar(select(Department)) is None:
            db.add(Department(name='Acceptance Dept', name_en='Acceptance Dept', active=True))
    with SessionLocal.begin() as db:
        dep = db.scalar(select(Department))
        if db.scalar(select(Employee).where(Employee.code == 'LATE-YEAR-1')) is None:
            from datetime import date
            emp = Employee(code='LATE-YEAR-1', full_name='Acceptance Late Year', hire_date=date(2025, 3, 1),
                department_id=dep.id, position='Acceptance', basic_salary=5000, daily_hours=8)
            db.add(emp); db.flush()
            # Service covers the earning year and the attendance register says nothing about it: the screen cannot
            # settle the month and must say why.
            db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(2025, 3, 1)))
    with TestClient(main.app) as c:
        token = re.search(r'name="csrf_token" value="([^"]+)"', c.get('/login').text).group(1)
        assert c.post('/login', data={'csrf_token': token, 'username': 'late-year-hr', 'password': PW},
            follow_redirects=False).status_code == 303
        page = c.get('/leave/late-year-preservation', params={'year': '2025'}).text
    body = re.sub(r'<[^>]+>', ' ', page)
    assert 'LATE-YEAR-1' in page, 'the seeded employee did not reach the screen at all'
    assert EVIDENCE in body, 'the blocked row did not name the cause'
    assert GENERIC not in body, 'the row fell back to the generic badge although its cause has a sentence'

"""Certificate source resolution: today's salary from the employee file, the last closed month as fallback.

No silent fallback either way: the returned source names the field it read and where the allowances came from,
and the certificate refuses when neither source has a salary.
"""
import hashlib
import json
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select

from app.allowance_catalog import total
from app.models import CAIRO_TZ, Employee, EmployeeServicePeriod, PayrollItem, PayrollRun
from app.salary_words import currency_words


class CertificateRefused(ValueError):
    pass


def certificate_source(db, employee_id):
    """The salary a certificate prints, and the record of where every figure came from.

    Mo, 8 Dec 2026, through Main (CERT-1): the certificate prints today's salary from the employee file - the basic
    salary on the employee record plus the employee's current monthly allowances. The last closed payroll month is the
    fallback for a record that cannot supply the basic salary, not the source itself. The returned source names the
    field it read and where the allowances came from, so a reviewer can see which of the two it was.
    """
    employee = db.get(Employee, employee_id, populate_existing=True)
    if employee is None or employee.status != 'active':
        raise CertificateRefused('اختر موظفا موجودا وما زال يعمل بالفندق.')
    def _latest(*statuses):
        return db.execute(select(PayrollItem, PayrollRun).join(PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id)
            .where(PayrollItem.employee_id == employee_id, PayrollRun.status.in_(statuses))
            .order_by(PayrollRun.period_start.desc(), PayrollRun.id.desc()).limit(1)).first()
    latest = _latest('draft', 'reopened', 'approved', 'closed')
    closed = _latest('closed')
    basic_from_file = Decimal(str(employee.basic_salary or 0))
    if basic_from_file > 0:
        basic = basic_from_file
        basic_field, salary_source = 'Employee.basic_salary', 'employee_file'
    elif closed is not None:
        basic = Decimal(str(closed[0].salary_basis))
        basic_field, salary_source = 'PayrollItem.salary_basis', 'last_closed_month'
    else:
        raise CertificateRefused("لا يمكن إصدار الشهادة: لا يوجد راتب مسجل في ملف الموظف، ولا يوجد شهر رواتب مقفول.")
    # The employee card has no allowance editor: the recorded current monthly allowances are the rows on the
    # employee's latest payroll item, and they are the same rows payroll adds to the gross.
    allowances, allowance_period, item_id, run_id = Decimal('0.00'), None, None, None
    if latest is not None:
        latest_item, latest_run = latest
        db.refresh(latest_item, ['allowances'])
        item_id, run_id = latest_item.id, latest_run.id
        if latest_item.allowances:
            allowances = total(latest_item)
            allowance_period = latest_run.period_start.isoformat()
    month = allowance_period or (closed[1].period_start.isoformat() if closed is not None else None)
    start = db.scalar(select(EmployeeServicePeriod.start_date).where(
        EmployeeServicePeriod.employee_id == employee_id, EmployeeServicePeriod.end_date.is_(None))
        .order_by(EmployeeServicePeriod.start_date.desc()).limit(1)) or employee.hire_date
    salary = basic + allowances
    # Printed money: the certificate states whole pounds, and the words say the same figure that is printed
    # (Mo, 5 Dec 2026: no piastres; applied here on 6 Dec, item 2 of his answers).
    from app.print_amounts import printed_pounds
    shown = printed_pounds(salary)
    ar, zh = currency_words(shown)
    values = dict(employee_name=employee.full_name, national_id=employee.national_id or '',
                  start_date=start.isoformat(), date=datetime.now(CAIRO_TZ).date().isoformat(),
                  salary=str(shown), salary_words_ar=ar, salary_words_zh=zh,
                  latin_name='', bank_ar='', bank_zh='')
    source = dict(employee_id=employee.id, item_id=item_id, run_id=run_id,
                  month=month, basic=str(basic), basic_field=basic_field, salary_source=salary_source,
                  allowances=str(allowances),
                  allowances_source=(f'PayrollItemAllowance {allowance_period}' if allowance_period else 'none'),
                  total=str(salary), employee_name=employee.full_name,
                  national_id=employee.national_id or '', start_date=start.isoformat())
    source['digest'] = hashlib.sha256(json.dumps(source, ensure_ascii=True, sort_keys=True).encode()).hexdigest()
    return source, values

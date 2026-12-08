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

    Mo, 1 Dec 2026 and 2 Dec 2026, restated through Main on 8 Dec 2026 (CERT-1): the certificate prints the salary in
    force on the first day of the month it is issued in, as one total - the basic salary plus every allowance and
    component recorded for that month. When that month has no payroll figures yet it falls back to the last month
    that recorded allowances, and only then to the employee file. A salary that has not taken effect yet is never
    printed. The source names the month it read, so a reviewer can see which of the three it was.
    """
    employee = db.get(Employee, employee_id, populate_existing=True)
    if employee is None or employee.status != 'active':
        raise CertificateRefused('اختر موظفا موجودا وما زال يعمل بالفندق.')
    issued_month = datetime.now(CAIRO_TZ).date().replace(day=1)

    def _latest_at_or_before(*statuses):
        return db.execute(select(PayrollItem, PayrollRun).join(PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id)
            .where(PayrollItem.employee_id == employee_id, PayrollRun.status.in_(statuses),
                   PayrollRun.period_start <= issued_month)
            .order_by(PayrollRun.period_start.desc(), PayrollRun.id.desc()).limit(1)).first()

    def _with_allowances(*statuses):
        for item, run in db.execute(select(PayrollItem, PayrollRun)
                                    .join(PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id)
                                    .where(PayrollItem.employee_id == employee_id,
                                           PayrollRun.status.in_(statuses),
                                           PayrollRun.period_start <= issued_month)
                                    .order_by(PayrollRun.period_start.desc(), PayrollRun.id.desc())).all():
            db.refresh(item, ['allowances'])
            if item.allowances:
                return item, run
        return None

    current = _latest_at_or_before('draft', 'reopened', 'approved', 'closed')
    basic = Decimal('0.00')
    basic_field, salary_source, item_id, run_id, salary_month = 'Employee.basic_salary', 'employee_file', None, None, None
    if current is not None:
        current_item, current_run = current
        item_id, run_id = current_item.id, current_run.id
        if Decimal(str(current_item.salary_basis or 0)) > 0:
            basic = Decimal(str(current_item.salary_basis))
            basic_field, salary_source = 'PayrollItem.salary_basis', 'payroll_month'
            salary_month = current_run.period_start.isoformat()
    if basic <= 0:
        basic_from_file = Decimal(str(employee.basic_salary or 0))
        if basic_from_file > 0:
            basic = basic_from_file
            basic_field, salary_source = 'Employee.basic_salary', 'employee_file'
        else:
            closed = _latest_at_or_before('closed')
            if closed is None:
                raise CertificateRefused(
                    "لا يمكن إصدار الشهادة: لا يوجد راتب مسجل في ملف الموظف، ولا يوجد شهر رواتب مقفول.")
            basic = Decimal(str(closed[0].salary_basis))
            basic_field, salary_source = 'PayrollItem.salary_basis', 'last_closed_month'
            salary_month = closed[1].period_start.isoformat()
    # The allowances come from the issued month when it has any recorded, otherwise from the last month that did;
    # they are the same rows payroll adds to the gross.
    allowances, allowance_period = Decimal('0.00'), None
    holder = _with_allowances('draft', 'reopened', 'approved', 'closed')
    if holder is not None:
        holder_item, holder_run = holder
        allowances = total(holder_item)
        allowance_period = holder_run.period_start.isoformat()
        if item_id is None:
            item_id, run_id = holder_item.id, holder_run.id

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
                  month=salary_month, issued_month=issued_month.isoformat(),
                  basic=str(basic), basic_field=basic_field, salary_source=salary_source,
                  allowances=str(allowances),
                  allowances_source=(f'PayrollItemAllowance {allowance_period}' if allowance_period else 'none'),
                  total=str(salary), employee_name=employee.full_name,
                  national_id=employee.national_id or '', start_date=start.isoformat())
    source['digest'] = hashlib.sha256(json.dumps(source, ensure_ascii=True, sort_keys=True).encode()).hexdigest()
    return source, values

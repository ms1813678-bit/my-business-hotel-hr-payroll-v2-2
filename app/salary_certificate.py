"""Certificate source resolution. Last closed payroll month, no silent fallback."""
import hashlib
import json
from datetime import datetime

from sqlalchemy import select

from app.allowance_catalog import total
from app.models import CAIRO_TZ, Employee, EmployeeServicePeriod, PayrollItem, PayrollRun
from app.salary_words import currency_words


class CertificateRefused(ValueError):
    pass


def certificate_source(db, employee_id):
    employee = db.get(Employee, employee_id, populate_existing=True)
    if employee is None or employee.status != 'active':
        raise CertificateRefused('اختر موظفا موجودا وما زال يعمل بالفندق.')
    pair = db.execute(select(PayrollItem, PayrollRun).join(PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id)
        .where(PayrollItem.employee_id == employee_id, PayrollRun.status == 'closed')
        .order_by(PayrollRun.period_start.desc(), PayrollRun.id.desc()).limit(1)).first()
    if pair is None:
        raise CertificateRefused('لا يوجد شهر رواتب مقفول لهذا الموظف. لا يمكن إصدار الشهادة من غير مصدر مقفول.')
    item, run = pair
    db.refresh(item, ['allowances'])
    start = db.scalar(select(EmployeeServicePeriod.start_date).where(
        EmployeeServicePeriod.employee_id == employee_id, EmployeeServicePeriod.end_date.is_(None))
        .order_by(EmployeeServicePeriod.start_date.desc()).limit(1)) or employee.hire_date
    salary = item.salary_basis + total(item)
    # Printed money: the certificate states whole pounds, and the words say the same figure that is printed
    # (Mo, 5 Dec 2026: no piastres; applied here on 6 Dec, item 2 of his answers).
    from app.print_amounts import printed_pounds
    shown = printed_pounds(salary)
    ar, zh = currency_words(shown)
    values = dict(employee_name=employee.full_name, national_id=employee.national_id or '',
                  start_date=start.isoformat(), date=datetime.now(CAIRO_TZ).date().isoformat(),
                  salary=str(shown), salary_words_ar=ar, salary_words_zh=zh,
                  latin_name='', bank_ar='', bank_zh='')
    source = dict(employee_id=employee.id, item_id=item.id, run_id=run.id,
                  month=run.period_start.isoformat(), basic=str(item.salary_basis),
                  allowances=str(total(item)), total=str(salary), employee_name=employee.full_name,
                  national_id=employee.national_id or '', start_date=start.isoformat())
    source['digest'] = hashlib.sha256(json.dumps(source, ensure_ascii=True, sort_keys=True).encode()).hexdigest()
    return source, values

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


def certificate_number_check(submitted, source):
    """The sheet prints the number HR typed, and the letters are computed from that same number (decision 2, restored).

    Main, 9 Dec 2026: a typed total that differs from the month's approved total is a warning the clerk sees on the
    review page, never a refusal. The sheet prints the typed figure and its words are computed from it, so a
    certificate can never show a number that disagrees with its own letters. The approved ceiling is a basic-salary
    limit and stays a refusal; the total itself may sit above it because allowances add to it.
    """
    from app.employee_limits import MAX_BASIC_SALARY
    from app.print_amounts import printed_pounds
    if Decimal(str(source['basic'])) > MAX_BASIC_SALARY:
        raise CertificateRefused('الراتب الأساسي أكبر من الحد المسموح')
    # A typed total beyond the ceiling is refused while the approved month itself sits inside it: the warning path
    # prints whatever HR typed, and a request that skipped the form's own max attribute must not be able to print a
    # two-million figure (CERT-H, 9 Dec 2026). A month whose own total is already above the ceiling stays printable,
    # because that is allowances lifting a legal basic, not a typed number.
    if (Decimal(str(submitted)) > MAX_BASIC_SALARY
            and Decimal(str(source['total'])) <= MAX_BASIC_SALARY):
        raise CertificateRefused('الراتب أكبر من الحد المسموح')
    return str(printed_pounds(Decimal(str(submitted))))


def certificate_source(db, employee_id):
    """The salary a certificate prints, and the record of where every figure came from.

    CERT-1 (Main, 9 Dec 2026): one month feeds both figures. The certificate reads the newest payroll month that is
    closed or approved and starts on or before the month of issue: the basic is that item's salary basis and the
    allowances are that same item's allowances. A draft, a reopened month or the employee file is never printed, and
    when no such month exists the certificate refuses instead of falling back to a number nobody approved. The source
    names the month it read, so a reviewer can see which one it was.
    """
    employee = db.get(Employee, employee_id, populate_existing=True)
    if employee is None or employee.status != 'active':
        raise CertificateRefused('اختر موظفا موجودا وما زال يعمل بالفندق.')
    issued_month = datetime.now(CAIRO_TZ).date().replace(day=1)
    row = db.execute(select(PayrollItem, PayrollRun).join(PayrollRun, PayrollItem.payroll_run_id == PayrollRun.id)
                     .where(PayrollItem.employee_id == employee_id,
                            PayrollRun.status.in_(('closed', 'approved')),
                            PayrollRun.period_start <= issued_month)
                     .order_by(PayrollRun.period_start.desc(), PayrollRun.id.desc()).limit(1)).first()
    if row is None:
        raise CertificateRefused(
            'لا يمكن إصدار الشهادة: لا يوجد شهر رواتب مقفول أو معتمد لهذا الموظف. اقفل شهر الرواتب أولا.')
    month_item, month_run = row
    db.refresh(month_item, ['allowances'])
    basic = Decimal(str(month_item.salary_basis or 0))
    allowances = total(month_item)
    salary_month = month_run.period_start.isoformat()
    basic_field, salary_source = 'PayrollItem.salary_basis', 'payroll_month'
    item_id, run_id = month_item.id, month_run.id
    allowance_period = salary_month if allowances > 0 else None
    if basic <= 0:
        raise CertificateRefused(
            'لا يمكن إصدار الشهادة: شهر الرواتب المقفول لا يحمل راتبا أساسيا لهذا الموظف.')
    start = db.scalar(select(EmployeeServicePeriod.start_date).where(
        EmployeeServicePeriod.employee_id == employee_id, EmployeeServicePeriod.end_date.is_(None))
        .order_by(EmployeeServicePeriod.start_date.desc()).limit(1)) or employee.hire_date
    salary = basic + allowances
    # Printed money: the certificate states whole pounds, and the words say the same figure that is printed
    # (Mo, 5 Dec 2026: no piastres; applied here on 6 Dec, item 2 of his answers).
    from app.print_amounts import printed_pounds
    shown = printed_pounds(salary)
    ar, zh = currency_words(shown)
    # A foreign employee has no national ID: the sheet prints the passport and names the line after it (Mo through
    # Main, 9 Dec 2026 - a foreign employee must be able to get a certificate, and a passport must never print under
    # the name "national ID").
    passport = (employee.nationality or 'egyptian') != 'egyptian' and (employee.passport_number or '').strip()
    id_kind = 'passport' if passport else 'national'
    document_number = (employee.passport_number or '') if passport else (employee.national_id or '')
    values = dict(employee_name=employee.full_name, national_id=document_number, id_kind=id_kind,
                  start_date=start.isoformat(), date=datetime.now(CAIRO_TZ).date().isoformat(),
                  salary=str(shown), salary_words_ar=ar, salary_words_zh=zh,
                  latin_name='', bank_ar='', bank_zh='')
    source = dict(employee_id=employee.id, item_id=item_id, run_id=run_id,
                  month=salary_month, issued_month=issued_month.isoformat(),
                  basic=str(basic), basic_field=basic_field, salary_source=salary_source,
                  allowances=str(allowances),
                  allowances_source=(f'PayrollItemAllowance {allowance_period}' if allowance_period else 'none'),
                  total=str(salary), employee_name=employee.full_name,
                  national_id=document_number, id_kind=id_kind, start_date=start.isoformat())
    source['digest'] = hashlib.sha256(json.dumps(source, ensure_ascii=True, sort_keys=True).encode()).hexdigest()
    return source, values

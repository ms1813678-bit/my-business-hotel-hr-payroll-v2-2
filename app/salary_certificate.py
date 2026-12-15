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
from app.ar_translit import latin_name
from app.models import CAIRO_TZ, Employee, EmployeeServicePeriod, PayrollItem, PayrollRun
from app.salary_words import currency_words


class CertificateRefused(ValueError):
    pass


def basic_salary_within_ceiling(basic) -> None:
    """Refuse a basic salary above the approved ceiling.

    The ceiling is Mo's decision, not an inference: on 6 Dec 2026 he chose one million between one hundred thousand and
    one million (/memory/knowledge/decisions/my-business-hotel-final-review-choices.md, third review of 6 Dec, wamid
    ...QTVDNzc4OEU1MzhBMjU2RDE4REY3OTM1MkRFNDE1N0EA). The check lived inside the certificate number check that was
    reverted; the ceiling keeps its source, so it stands on its own here.
    """
    from app.employee_limits import MAX_BASIC_SALARY
    if Decimal(str(basic)) > MAX_BASIC_SALARY:
        raise CertificateRefused('الراتب الأساسي أكبر من الحد المسموح وهو مليون جنيه. راجع الراتب في ملف الموظف قبل إصدار الشهادة.')


def certificate_basic_ceiling(source, language='ar'):
    """Refuse a certificate built from a record whose basic salary is above the ceiling, in the page's language.

    A record can reach the table through sync or restore with a figure the form would never accept, and the certificate
    would print it. The ceiling is a check of its own, not a side effect of the number check.
    """
    from app.i18n import translate_text
    try:
        basic_salary_within_ceiling(source['basic'])
    except CertificateRefused as exc:
        raise CertificateRefused(translate_text(str(exc), language)) from exc


def certificate_words(shown):
    """The words the certificate prints and the words its review screen shows - one call, so they cannot part."""
    return currency_words(shown, unit=False)


def certificate_source(db, employee_id):
    """The salary a certificate prints, and the record of where every figure came from.

    Mo, 1 Dec 2026 and 2 Dec 2026, restated on 8 Dec 2026 (CERT-1): the certificate prints the salary in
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

    # The salary in force on the first day of the issued month, read from the same history snapshot payroll and the
    # clearance prefill use (CERT-1, Mo, 8 Dec 2026): a raise effective before that day is printed, a
    # later one is not. Only when the history holds no salary does the certificate fall back, first to the last closed
    # month and then to the employee file, exactly as the docstring says.
    from app.payroll_workflow import _employee_snapshot_on_date
    basic = Decimal('0.00')
    basic_field, salary_source, item_id, run_id, salary_month = 'Employee.basic_salary', 'employee_file', None, None, None
    try:
        snapshot, _changes = _employee_snapshot_on_date(db, employee, issued_month)
        basic = Decimal(str(snapshot.get('basic_salary') or 0))
    except ValueError as exc:
        raise CertificateRefused(
            "لا يمكن إصدار الشهادة: سجل تغييرات الراتب غير متسق، راجعه قبل الإصدار.") from exc
    if basic > 0:
        basic_field, salary_source = 'Employee.basic_salary', 'salary_history'
        salary_month = issued_month.isoformat()
    else:
        closed = _latest_at_or_before('closed')
        if closed is not None and Decimal(str(closed[0].salary_basis or 0)) > 0:
            basic = Decimal(str(closed[0].salary_basis))
            basic_field, salary_source = 'PayrollItem.salary_basis', 'last_closed_month'
            salary_month = closed[1].period_start.isoformat()
            item_id, run_id = closed[0].id, closed[1].id
        else:
            basic_from_file = Decimal(str(employee.basic_salary or 0))
            if basic_from_file <= 0:
                raise CertificateRefused(
                    "لا يمكن إصدار الشهادة: لا يوجد راتب مسجل في ملف الموظف، ولا يوجد شهر رواتب مقفول.")
            basic = basic_from_file
            basic_field, salary_source = 'Employee.basic_salary', 'employee_file'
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
    # (Mo, WhatsApp 6 Dec 2026 22:17–22:19: no piastres; applied here on 6 Dec, item 2 of his answers).
    from app.print_amounts import printed_pounds
    shown = printed_pounds(salary)
    # The field shows the same words the sheet prints, both generated from the figure: the screen used to fill it with
    # a form the cashier could edit while the sheet recomputed the words and ignored the edit (10 Dec 2026). "The same
    # words" is literal - the screen called this with the default and named the currency inside the parenthesis while the
    # sheet left it out, so the employee approved one sentence and the bank received another (15 Dec 2026).
    ar, zh = certificate_words(shown)
    # A foreign employee has no national ID: the sheet prints the passport and names the line after it (Mo through
    # 9 Dec 2026 - a foreign employee must be able to get a certificate, and a passport must never print under
    # the name "national ID").
    passport = (employee.nationality or 'egyptian') != 'egyptian' and (employee.passport_number or '').strip()
    id_kind = 'passport' if passport else 'national'
    document_number = (employee.passport_number or '') if passport else (employee.national_id or '')
    values = dict(employee_name=employee.full_name, national_id=document_number, id_kind=id_kind,
                  start_date=start.isoformat(), date=datetime.now(CAIRO_TZ).date().isoformat(),
                  salary=str(shown), salary_words_ar=ar, salary_words_zh=zh,
                  # The Latin name was a hard-coded empty string here, so the certificate printed the Arabic name
                  # inside an English and a Chinese sentence even when a Latin spelling was stored. One generator
                  # decides it now.
                  latin_name=latin_name(employee), bank_ar='', bank_zh='')
    source = dict(employee_id=employee.id, item_id=item_id, run_id=run_id,
                  month=salary_month, issued_month=issued_month.isoformat(),
                  basic=str(basic), basic_field=basic_field, salary_source=salary_source,
                  allowances=str(allowances),
                  allowances_source=(f'PayrollItemAllowance {allowance_period}' if allowance_period else 'none'),
                  total=str(salary), employee_name=employee.full_name,
                  national_id=document_number, id_kind=id_kind, start_date=start.isoformat())
    source['digest'] = hashlib.sha256(json.dumps(source, ensure_ascii=True, sort_keys=True).encode()).hexdigest()
    return source, values

"""Read-only, unexposed workbook source facts. No balance projection or posting.

Explicit employee/window selection is supplied by a future authorized adapter.
Current ledger totals are NOT carry/accrual/available balances for that window.
The digest is freshness evidence only, not proof of a chosen policy or grant.
"""
import json
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from hashlib import sha256

from sqlalchemy import String, cast, select, text

from app.department_workbook_guard import bounded_workbook_operation
from app.leave_day_calculations import employed_dates
from app.models import (
    AbsenceDayWeight,
    EmployeeInsuranceEntry,
    Department,
    Employee,
    EmployeeServicePeriod,
    LeaveBalanceTransaction,
    LeaveHoliday,
    LeaveMonthClose,
    LeaveRegisterEntry,
    LeaveType,
)
from app.restore_lock import take_exclusive_credential_gate, take_shared_credential_gate


@dataclass(frozen=True)
class WorkbookSourceFacts:
    canonical_json: str
    digest: str
    employed_dates: tuple[tuple[int, frozenset[date]], ...]
    missing_service_employee_ids: tuple[int, ...]


@bounded_workbook_operation
def read_workbook_source(db, *, department_id, employee_ids, window_start,
                         month_start, policy_digest, expected_epoch, writing=True, prior_usage_from=None):
    """Hold restore and SHARE table locks until caller transaction ends.

    SHARE blocks normal DML, including inserts absent from earlier row sets.
    This is intentionally coarse offline preparation, not a deployed fast path.
    Caller must call BEFORE source-dependent reads and must not commit between
    this snapshot and binding/preparation. PostgreSQL READ COMMITTED required;
    no SQLite locking equivalence is claimed. No automatic retry on lock timeout.
    """
    if db.get_bind().dialect.name != 'postgresql':
        raise RuntimeError('Workbook source snapshots require PostgreSQL locking.')
    if (type(department_id) is not int or department_id < 1 or type(employee_ids) is not tuple
            or not 1 <= len(employee_ids) <= 300
            or any(type(i) is not int or i < 1 for i in employee_ids)
            or len(set(employee_ids)) != len(employee_ids)):
        raise ValueError('Explicit bounded unique employee selection required.')
    if (type(month_start) is not date or month_start.day != 1
            or type(window_start) is not date or window_start > month_start):
        raise ValueError('Explicit source window and month required.')
    if (not isinstance(policy_digest, str) or len(policy_digest) != 64
            or any(c not in '0123456789abcdef' for c in policy_digest)):
        raise ValueError('Explicit policy digest required.')
    # The gate follows the caller, and the default is the exclusive one on purpose: this read sits under money paths
    # too (`verify_transition_for_month` from `require_transition_before_money` inside `confirm_leave`,
    # app/leave_workflow.py:279), and a write path that has not taken the gate at its entry must not lose it here by
    # default. A caller that knows it is serving a read passes writing=False and takes the shared gate instead. This
    # call used to be unconditional, so every clearance request walked the termination chain down to here and took the
    # exclusive gate inside a request that already held the shared one: 500 in ar, en and zh (reviewer, 10 Dec 2026).
    if writing:
        take_exclusive_credential_gate(db, expected_epoch=expected_epoch)
    else:
        take_shared_credential_gate(db, expected_epoch=expected_epoch)
    db.execute(text('LOCK TABLE departments, employees, employee_service_periods, '
                    'leave_register_entries, leave_holidays, leave_month_close, '
                    'leave_balance_transactions, leave_types, employee_insurance_entries, absence_day_weights IN SHARE MODE'))
    if db.connection().get_isolation_level() != 'READ COMMITTED':
        raise RuntimeError('Fresh READ COMMITTED transaction required.')
    end = date(month_start.year, month_start.month, monthrange(month_start.year, month_start.month)[1])
    ids = sorted(employee_ids)
    def rows(stmt):
        return [dict(row) for row in db.execute(stmt).mappings()]
    with db.no_autoflush:
        department = rows(select(Department.id, Department.name, Department.active).where(Department.id == department_id))
        employees = rows(select(Employee.id, Employee.code, Employee.full_name, Employee.department_id,
                         Employee.hire_date, Employee.birth_date,
                         cast(Employee.prior_insurance_years, String).label('prior_insurance_years'),
                         Employee.insurance_years_entered_on,
                         # The leave-law flags travel with the source from version 2: the tier needs them, and a
                         # source built without them reads as "no flag" (law 14/2025 article 124, 9 Dec 2026).
                         Employee.disability_category, Employee.hazardous_work)
                         .where(Employee.id.in_(ids)).order_by(Employee.id))
        entry_rows = rows(select(EmployeeInsuranceEntry.id, EmployeeInsuranceEntry.employee_id, EmployeeInsuranceEntry.kind,
                                 cast(EmployeeInsuranceEntry.whole_years, String).label('whole_years'),
                                 EmployeeInsuranceEntry.entered_on, EmployeeInsuranceEntry.birth_date,
                                 EmployeeInsuranceEntry.effective_month)
                          .where(EmployeeInsuranceEntry.employee_id.in_(ids)).order_by(EmployeeInsuranceEntry.id))
        by_employee = {}
        for entry in entry_rows:
            by_employee.setdefault(entry['employee_id'], []).append(entry)
        entries_key = {}
        for e in employees:
            mine = by_employee.get(e['id'], [])
            if not any(x['kind'] == 'entry' for x in mine):
                continue  # no HR entry (a baseline is only a copy): the employee row (the mirror) is the source, byte for byte
            # An employee with an HR entry never reads the mirror: the three fields come from the entry in force for M.
            visible = [{k: v for k, v in x.items() if k != 'employee_id'} for x in mine
                       if x['effective_month'] is None or x['effective_month'] <= month_start]
            if any(x['kind'] == 'entry' for x in visible):
                entries_key[str(e['id'])] = visible
            force = None
            for x in visible:
                if x['effective_month'] is None:
                    rank = (0, date.min, x['id'])
                else:
                    rank = (1, x['effective_month'], x['id'])
                if force is None or rank > force[0]:
                    force = (rank, x)
            force = force[1] if force else None
            e['birth_date'] = force['birth_date'] if force else None
            e['prior_insurance_years'] = force['whole_years'] if force else None
            e['insurance_years_entered_on'] = force['entered_on'] if force else None
        # An unset entry date is left out, so every source built before the counter keeps its exact shape and digest.
        employees = [{k: v for k, v in e.items() if not (k == 'insurance_years_entered_on' and v is None)} for e in employees]
        if not department or len(employees) != len(ids) or any(e['department_id'] != department_id for e in employees):
            raise ValueError('Resolved employee/department selection no longer matches.')
        periods = rows(select(EmployeeServicePeriod.id, EmployeeServicePeriod.employee_id,
            EmployeeServicePeriod.start_date, EmployeeServicePeriod.end_date)
            .where(EmployeeServicePeriod.employee_id.in_(ids)).order_by(EmployeeServicePeriod.id))
        register = rows(select(LeaveRegisterEntry.id, LeaveRegisterEntry.employee_id,
            LeaveRegisterEntry.work_date, LeaveRegisterEntry.code, LeaveRegisterEntry.revision,
            LeaveRegisterEntry.certificate_attached, LeaveRegisterEntry.leave_record_id)
            .where(LeaveRegisterEntry.employee_id.in_(ids), LeaveRegisterEntry.work_date >= window_start,
                   LeaveRegisterEntry.work_date <= end).order_by(LeaveRegisterEntry.id))
        weights = rows(select(AbsenceDayWeight.employee_id, AbsenceDayWeight.work_date)
            .where(AbsenceDayWeight.employee_id.in_(ids), AbsenceDayWeight.work_date >= window_start,
                   AbsenceDayWeight.work_date <= end).order_by(AbsenceDayWeight.employee_id, AbsenceDayWeight.work_date))
        # Usage between an opening basis and the window start is NOT clipped away: only the accrual is clipped there.
        # The register read above starts at the window, so a basis recorded in November or December would otherwise
        # lose every usage of the rest of that year and the employee would gain those days back (9 Dec 2026).
        # Read only when the caller names the basis, and carry the key only when there is something to carry, so every
        # source built without it keeps its exact shape and digest.
        pre_window_usage = []
        if type(prior_usage_from) is date and prior_usage_from < window_start:
            pre_window_usage = rows(select(LeaveRegisterEntry.id, LeaveRegisterEntry.employee_id,
                LeaveRegisterEntry.work_date, LeaveRegisterEntry.code, LeaveRegisterEntry.revision)
                .where(LeaveRegisterEntry.employee_id.in_(ids), LeaveRegisterEntry.work_date >= prior_usage_from,
                       LeaveRegisterEntry.work_date < window_start).order_by(LeaveRegisterEntry.id))
        ledger = rows(select(LeaveBalanceTransaction.id, LeaveBalanceTransaction.employee_id,
            LeaveBalanceTransaction.leave_type_id, LeaveBalanceTransaction.transaction_type,
            cast(LeaveBalanceTransaction.days_delta, String).label('days_delta'),
            cast(LeaveBalanceTransaction.exact_numerator, String).label('exact_numerator'),
            cast(LeaveBalanceTransaction.exact_denominator, String).label('exact_denominator'),
            LeaveBalanceTransaction.leave_record_id, LeaveBalanceTransaction.source_operation_key,
            LeaveBalanceTransaction.source_digest, LeaveBalanceTransaction.earning_year,
            LeaveBalanceTransaction.released_on).where(LeaveBalanceTransaction.employee_id.in_(ids))
            .order_by(LeaveBalanceTransaction.id))
        for row in ledger:
            if row['exact_numerator'] is None and row['exact_denominator'] is None:
                # Preserve legacy source canonical bytes, including PG finite scale.
                del row['exact_numerator']
                del row['exact_denominator']
            else:
                from types import SimpleNamespace
                from decimal import Decimal
                from app.leave_exact_amount import ledger_amount, exact_text
                amount = ledger_amount(SimpleNamespace(days_delta=None if row['days_delta'] is None else Decimal(row['days_delta']),
                    exact_numerator=Decimal(row['exact_numerator']) if row['exact_numerator'] is not None else None,
                    exact_denominator=Decimal(row['exact_denominator']) if row['exact_denominator'] is not None else None))
                row['days_delta'] = exact_text(amount)
        kinds = rows(select(LeaveType.id, LeaveType.code, LeaveType.active, LeaveType.tracks_balance).order_by(LeaveType.id))
        holidays = rows(select(LeaveHoliday.id, LeaveHoliday.holiday_date).where(
            LeaveHoliday.holiday_date >= window_start, LeaveHoliday.holiday_date <= end).order_by(LeaveHoliday.id))
        closures = rows(select(LeaveMonthClose.id, LeaveMonthClose.year, LeaveMonthClose.month,
            LeaveMonthClose.policy_snapshot_json).where(
                (LeaveMonthClose.year * 12 + LeaveMonthClose.month) >= window_start.year * 12 + window_start.month,
                (LeaveMonthClose.year * 12 + LeaveMonthClose.month) <= end.year * 12 + end.month).order_by(LeaveMonthClose.id))
    employed = tuple((i, employed_dates(month_start, end,
        [(p['start_date'], p['end_date']) for p in periods if p['employee_id'] == i])) for i in ids)
    missing = tuple(i for i in ids if not any(p['employee_id'] == i for p in periods))
    # Version 2 carries the two leave-law flags on every employee row. Version 1 sources stay readable exactly as
    # they are - every reader asks for the flags with .get(), so an old source simply has no flag - and a source is
    # rebuilt at the new version the next time it is generated (9 Dec 2026).
    source = {'version': 2, 'department': department, 'employees': employees, 'service_periods': periods,
        'register': register, 'ledger': ledger, 'leave_types': kinds, 'holidays': holidays, 'closures': closures,
        'window_start': window_start, 'month_start': month_start, 'policy_digest': policy_digest}
    if weights:
        source['absence_weights'] = weights  # only when a weight exists, so older digests stay byte-identical
    if entries_key:
        source['insurance_entries'] = entries_key  # only when an HR entry exists, so older digests stay byte-identical
    if pre_window_usage:
        source['pre_window_usage'] = pre_window_usage  # only when the caller named a basis before the window
    canonical = json.dumps(source, sort_keys=True, ensure_ascii=False, separators=(',', ':'),
                           default=lambda value: value.isoformat() if type(value) is date else (_ for _ in ()).throw(TypeError()))
    return WorkbookSourceFacts(canonical, sha256(canonical.encode()).hexdigest(), employed, missing)

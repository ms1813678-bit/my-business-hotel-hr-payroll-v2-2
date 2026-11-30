"""Year boundary with an entry-backed employee: HR enters insurance years after the closing months are posted, then the
year transition reads the source (which now carries the entries) and still reviews and records. Synthetic data only."""
from datetime import date

import pytest
from sqlalchemy import select

from app.insurance_entry_service import record_insurance_entry
from app.leave_year_transition import record_year_transition, review_year_transition
from app.models import Employee, EmployeeInsuranceEntry, LeaveMonthEarning, LeaveYearTransition
from insurance_pg_helpers import MAIN
from tests.test_leave_year_transition import prepared, prior_year, history_context, context  # noqa: F401,F811


@pytest.mark.parametrize('prior_year', [{'hire_date': date(2025, 1, 1), 'used_annual': 6}], indirect=True)
def test_year_transition_after_a_correction_on_an_entry_backed_employee(prior_year):  # noqa: F811
    db, sources = prepared(prior_year)
    employee = db.get(Employee, sources['W']['employee_id'])
    months = sorted(db.scalars(select(LeaveMonthEarning.month_start).where(LeaveMonthEarning.employee_id == employee.id)).all())
    call = dict(source_selections=sources, reason='Synthetic transition checkpoint')
    before = review_year_transition(db, **call)
    effective = record_insurance_entry(db, employee_id=employee.id, role='assistant_manager', actor='syn', actor_id=None,
        whole_years=3, entered_on=date(2026, 12, 20), birth_date=date(1990, 1, 1), reason='Synthetic December correction',
        settings=MAIN, today=date(2026, 12, 21))
    assert db.scalars(select(EmployeeInsuranceEntry.kind).where(EmployeeInsuranceEntry.employee_id == employee.id)).all().count('entry') == 1
    if months:
        assert effective > months[-1]                       # a correction never lands on or before a posted month
    after = review_year_transition(db, **call)
    assert after['plan']['balances'] == before['plan']['balances']   # posted evidence and balances unchanged
    result = record_year_transition(db, operation_id='d' * 64, reviewed_digest=after['reviewed_digest'], human_confirmed=True, **call)
    assert result['ledger_delta'] == '0/1'
    assert db.scalar(select(LeaveYearTransition.id)) is not None

"""A mid-year insurance correction through the real monthly earning: posted months stay, the open month moves. Synthetic."""
import json
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

from app.department_workbook_source import read_workbook_source
from app.insurance_entry_service import record_insurance_entry
from app.leave_month_earning import _earning_binding, _verify_receipt, apply_month_earning, review_month_earning
from app.models import LeaveMonthEarning, LeaveRegisterEntry
from insurance_pg_helpers import MAIN
from tests.test_department_workbook_store import context  # noqa
from tests.test_leave_historical_evidence import history_context  # noqa
from tests.test_leave_month_earning_day_exact_pg import build, clock_in_2028  # noqa


def source(db, employee, auth, month):
    return json.loads(read_workbook_source(db, department_id=employee.department_id, employee_ids=(employee.id,),
        window_start=date(2025, 1, 1), month_start=month, policy_digest='a' * 64, expected_epoch=auth['expected_epoch']).canonical_json)


def with_insurance(args, employee, value):
    def make(month):
        a = args(month)
        a['current_insurance_years'] = {k: Decimal(value) for k in a['current_insurance_years']}
        return a
    return make


def post(db, args, month, key):
    review = review_month_earning(db, **args(month))
    apply_month_earning(db, operation_id=key * 64, reviewed_digest=review['reviewed_digest'], human_confirmed=True,
                        reason='Synthetic month', **args(month))
    return review['plan']


def test_posted_month_stays_and_open_month_takes_the_typed_years_from_day_one(history_context, clock_in_2028):  # noqa: F811
    db, _actor, auth, fact = history_context
    employee, args, _mark = build(db, auth, fact, date(2018, 1, 1), date(2025, 3, 1), policy_flags={'tier30_by_insurance_years': True})
    employee.prior_insurance_years = Decimal(7)
    args = with_insurance(args, employee, 0)
    for n in range(35, 70):
        db.add(LeaveRegisterEntry(employee_id=employee.id, work_date=date(2025, 3, 1) + timedelta(days=n), code='',
                                  source='reviewed-return', recorded_by='synthetic'))
    db.flush()
    march = date(2025, 3, 1)
    before = source(db, employee, auth, march)
    plan_march = post(db, args, march, 'a')
    assert plan_march['tier'] == 21
    row = db.scalar(select(LeaveMonthEarning).where(LeaveMonthEarning.month_start == march))
    binding_before = _earning_binding(before, march)
    # HR enters 10 whole years on 20 April: effective from April (first month with no receipt)
    effective = record_insurance_entry(db, employee_id=employee.id, role='assistant_manager', actor='syn', actor_id=None,
        whole_years=Decimal(10), entered_on=date(2025, 4, 20), birth_date=date(1990, 1, 1), reason='Synthetic correction',
        settings=MAIN, today=date(2028, 1, 15))
    assert effective == date(2025, 4, 1)
    after = source(db, employee, auth, march)
    assert _earning_binding(after, march) == binding_before            # the posted month's evidence is byte-identical
    assert 'insurance_entries' not in after                             # no HR entry is in force yet for March
    assert after['employees'][0]['prior_insurance_years'] == before['employees'][0]['prior_insurance_years']
    assert _verify_receipt(db, row)['ledger'] is not None               # the receipt still verifies
    april = date(2025, 4, 1)
    src_april = source(db, employee, auth, april)
    assert list(src_april['insurance_entries']) == [str(employee.id)]
    plan_april = review_month_earning(db, **args(april))['plan']
    assert plan_april['tier'] == 30 and plan_april.get('tier_segments') in (None, [[30, 1, 30]])  # counted from day 1, no growth
    # Every later caller (carry consumption, carry expiry, year transition, completed-year and year-2 net sources) reads the
    # source at its own later month and re-derives the posted month's binding from it: it must equal the stored one.
    stored = json.loads(row.source_json)['earning_binding']
    for later in (april, date(2025, 12, 1), date(2026, 1, 1)):
        assert _earning_binding(source(db, employee, auth, later), march) == stored
    # and the same later read on an employee WITHOUT entries is the legacy shape (no key)
    assert 'insurance_entries' not in before


def test_backfilled_baseline_keeps_the_source_and_binding_byte_identical(history_context, clock_in_2028):  # noqa: F811
    """The migration's INSERT..SELECT baseline for 5, 5.5 and NULL years (and a NULL-only employee): no byte moves."""
    from sqlalchemy import text
    db, _actor, auth, fact = history_context
    employee, _args, _mark = build(db, auth, fact, date(2018, 1, 1), date(2025, 3, 1))
    month = date(2025, 3, 1)
    for years, entered, birth in ((Decimal(5), None, date(1990, 1, 1)), (Decimal('5.5'), date(2024, 1, 1), date(1990, 1, 1)),
                                  (None, None, date(1990, 1, 1)), (None, date(2024, 1, 1), None)):
        savepoint = db.begin_nested()
        employee.prior_insurance_years, employee.insurance_years_entered_on, employee.birth_date = years, entered, birth
        db.flush()
        old = read_workbook_source(db, department_id=employee.department_id, employee_ids=(employee.id,),
            window_start=date(2025, 1, 1), month_start=month, policy_digest='a' * 64, expected_epoch=auth['expected_epoch'])
        db.execute(text("INSERT INTO employee_insurance_entries(employee_id, kind, whole_years, entered_on, birth_date, "
            "effective_month, reason) SELECT id, 'baseline', prior_insurance_years, insurance_years_entered_on, birth_date, "
            "NULL, 'b' FROM employees WHERE id = :e"), dict(e=employee.id))
        new = read_workbook_source(db, department_id=employee.department_id, employee_ids=(employee.id,),
            window_start=date(2025, 1, 1), month_start=month, policy_digest='a' * 64, expected_epoch=auth['expected_epoch'])
        assert new.canonical_json == old.canonical_json and new.digest == old.digest
        assert _earning_binding(json.loads(new.canonical_json), month) == _earning_binding(json.loads(old.canonical_json), month)
        savepoint.rollback()
        db.expire_all()


def test_without_receipts_the_effective_month_is_the_opening_baseline_not_the_hire_month(history_context, clock_in_2028):  # noqa: F811
    db, _actor, auth, fact = history_context
    employee, _args, _mark = build(db, auth, fact, date(2018, 1, 1), date(2025, 3, 1))
    employee.prior_insurance_years = Decimal(7)
    db.flush()
    from app.insurance_entry_service import effective_month_for
    assert effective_month_for(db, employee) == date(2025, 3, 1)       # baseline later than the 2018 hire
    got = record_insurance_entry(db, employee_id=employee.id, role='system_admin', actor='syn', actor_id=None,
        whole_years=Decimal(10), entered_on=date(2025, 3, 10), birth_date=date(1990, 1, 1), reason='Synthetic', settings=MAIN,
        today=date(2028, 1, 15))
    assert got == date(2025, 3, 1)

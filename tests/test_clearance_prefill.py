"""Clearance prefill (read-only). Synthetic data, SQLite like the sibling leaver tests.

The amounts below are what the prefill stores, and every amount payable is stored in whole pounds (Main, 8 Dec 2026):
the exact two-decimal figure the calculation reaches is still what the arithmetic tests pin, and the stored line is
that figure printed. `printed_pounds` is the same rounding the printed pages use, so the two never drift apart.
"""
from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.clearance_prefill import prefill, unrecovered_advance
from app.print_amounts import printed_pounds
from app.db import Base
from app.models import (AdvanceInstallment, AdvanceRequest, AuditLog, Department, Employee, EmployeeServicePeriod)

NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)


@pytest.fixture
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        dep = Department(name="Reception")
        s.add(dep); s.flush()
        for i, code in enumerate(("E1", "E2", "E3"), start=1):
            s.add(Employee(code=code, full_name=f"Dummy {code}", department_id=dep.id, position="p",
                           hire_date=date(2025, 1, 1), basic_salary=D("3000"), daily_hours=D("8"),
                           sync_uid=f"{i}{i}{i}{i}{i}{i}{i}{i}-1111-4111-8111-111111111111"))
        s.flush()
        s.add(EmployeeServicePeriod(employee_id=1, start_date=date(2025, 1, 1), end_date=date(2026, 3, 15), start_reason="s"))
        s.add(EmployeeServicePeriod(employee_id=2, start_date=date(2025, 1, 1), end_date=None, start_reason="s"))
        s.add(EmployeeServicePeriod(employee_id=3, start_date=date(2026, 3, 10), end_date=date(2026, 3, 20), start_reason="s"))
        s.flush()
        yield s


def advance(db, emp, amount, status="paid", inst="scheduled", months=(NOV,)):
    adv = AdvanceRequest(employee_id=emp, request_date=date(2026, 8, 18), payroll_month=date(2026, 8, 1),
        amount=D(amount) * len(months), salary_basis=D("3000"), reason="r", status=status, created_by="t")
    db.add(adv); db.flush()
    for n, m in enumerate(months, start=1):
        db.add(AdvanceInstallment(advance_request_id=adv.id, installment_number=n, amount=D(amount), payroll_month=m,
            scheduled_payment_date=date(m.year, m.month, 5), status=inst, created_at=datetime.utcnow()))
    db.flush()


def test_calendar_days_and_no_decision_is_incomplete_not_zero(db):
    r = prefill(db, 1)
    assert (r.days_in_month, r.days_worked, r.salary.amount) == (31, 15, D("1452"))        # exact 1451.61
    assert (r.status, r.reason, r.net) == ("incomplete", "leave_line_incomplete", None)
    assert r.paid_amount is None and r.received_declared is False and r.payment_source == "payroll_run"


def test_hired_mid_month_counts_from_service_start(db):
    r = prefill(db, 3)
    assert (r.days_worked, r.salary.amount) == (11, D("1065"))   # 10 to 20 March inclusive, exact 1064.52


def test_no_end_date_is_incomplete(db):
    r = prefill(db, 2)
    assert (r.status, r.reason, r.salary) == ("incomplete", "last_work_day_not_recorded", None)
    assert prefill(db, 99).reason == "employee_not_found"


def test_unrecovered_advance_rows_match_payroll_leaver_rule(db):
    advance(db, 1, "100", months=(NOV, DEC))
    advance(db, 1, "50", status="approved")            # not paid: not a debt
    advance(db, 1, "70", inst="applied")               # already deducted by a run
    advance(db, 1, "30", inst="cancelled")
    advance(db, 1, "20", inst="reversed")              # reversed is not owed (Main, 9 Dec 2026)
    assert unrecovered_advance(db, 1) == D("200.00")
    assert unrecovered_advance(db, 2) == D("0.00")


def test_payroll_item_is_never_proof_of_payment(db):
    r = prefill(db, 1)
    assert (r.payroll_item_status, r.paid_amount, r.received_declared) == (None, None, False)


from app.models import EmployeeChange


def test_unchecked_or_stale_leave_proof_fails_closed(db):
    for fresh, why in ((None, "leave_line_incomplete"), (False, "leave_line_incomplete")):
        assert prefill(db, 1, leave_fresh=fresh).reason == why   # no decision: incomplete before freshness matters


def test_advance_split_before_in_after_month(db):
    from app.clearance_prefill import split_advance
    rows = [(date(2026, 2, 1), D("10")), (date(2026, 3, 1), D("20")), (date(2026, 4, 1), D("30")), (date(2026, 5, 1), D("40"))]
    assert split_advance(rows, date(2026, 3, 15)) == (D("10"), D("20"), D("70"))
    advance(db, 1, "100", months=(date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)))
    r = prefill(db, 1)
    assert (r.advance_before_month, r.advance_in_month, r.advance_after_month) == (D("100.00"), D("100.00"), D("100.00"))
    assert (r.status, r.reason, r.net) == ("incomplete", "advance_installment_before_month_unapplied", None)


def test_mid_month_basic_change_uses_payroll_proration(db):
    db.get(Employee, 1).basic_salary = D("3100")
    db.add(EmployeeChange(employee_id=1, field_name="basic_salary", old_value="3000", new_value="3100",
                          effective_date=date(2026, 3, 11), reason="r"))
    db.flush()
    r = prefill(db, 1)
    # days 1-10 at 3000, days 11-15 at 3100, over 31: (30000 + 15500) / 31
    assert r.basic_salary == D("3000.00") and r.salary.amount == D("1468")       # exact 1467.74


def test_salary_is_as_of_month_start_not_latest_mirror(db):
    db.get(Employee, 1).basic_salary = D("4000")
    db.add(EmployeeChange(employee_id=1, field_name="basic_salary", old_value="3000", new_value="4000",
                          effective_date=date(2026, 6, 1), reason="r"))
    db.flush()
    assert prefill(db, 1).salary.amount == D("1452")        # March is paid on 3000, exact 1451.61


def test_history_gap_and_daily_hours_change_are_refused(db):
    db.get(Employee, 1).basic_salary = D("4000")      # latest differs and no change row explains it
    db.add(EmployeeChange(employee_id=1, field_name="basic_salary", old_value="3000", new_value="3500",
                          effective_date=date(2026, 6, 1), reason="r"))
    db.flush()
    assert prefill(db, 1).reason == "salary_history_inconsistent"


def test_check_leave_fresh_fails_closed(db):
    from app.clearance_prefill import check_leave_fresh
    ident = dict(actor_id=1, session_id="s", session_version=1, expected_epoch=None)
    assert check_leave_fresh(db, 1, ident) is False      # no decision recorded
    assert check_leave_fresh(db, 2, ident) is False      # no recorded last work day
    db.add(AuditLog(actor="hr", action="leave_termination_annual_decision", entity_type="leave_termination_decision",
                    entity_id="1:2026-03-15", new_value='{"selection_id": "%s", "operation_id": "%s", "evidence_sha256": "%s"}' % ("0" * 64, "a" * 64, "b" * 64), reason="r"))
    db.flush()
    assert check_leave_fresh(db, 1, ident) is False      # selection does not exist


def test_daily_hours_change_inside_final_month_is_refused(db):
    db.get(Employee, 1).daily_hours = D("6")
    db.add(EmployeeChange(employee_id=1, field_name="daily_hours", old_value="8", new_value="6",
                          effective_date=date(2026, 3, 10), reason="r"))
    db.flush()
    r = prefill(db, 1)
    assert (r.status, r.reason, r.salary, r.net) == ("incomplete", "daily_hours_change_in_month", None, None)
    # a change in another month is not in this month
    db.get(Employee, 1).daily_hours = D("8")
    db.query(EmployeeChange).delete()
    db.add(EmployeeChange(employee_id=1, field_name="daily_hours", old_value="6", new_value="8",
                          effective_date=date(2026, 5, 1), reason="r"))
    db.get(Employee, 1).daily_hours = D("8")
    db.flush()
    assert prefill(db, 1).reason != "daily_hours_change_in_month"


# Boundary traps from an unverified third-party list (Muse). Only the trap shapes are used; every expected number
# below is recomputed here by exact integer arithmetic (no float), not copied from that list.
from calendar import monthrange
from fractions import Fraction


def _expected(basic, y, m, days):
    dim = monthrange(y, m)[1]
    cents = Fraction(basic) * 100 * days / dim
    n, r = divmod(cents.numerator, cents.denominator)
    return D(n + (1 if r * 2 >= cents.denominator else 0)) / 100


CASES = [  # (basic, (y, m), periods as ((y,m,d),(y,m,d)) inclusive, distinct days)
    ("leap_feb_last_day_only", 12000, (2028, 2), [((2028, 2, 29), (2028, 2, 29))], 1),
    ("plain_feb_last_day_only", 12000, (2027, 2), [((2027, 2, 28), (2027, 2, 28))], 1),
    ("overlap_not_summed", 9000, (2028, 3), [((2028, 3, 1), (2028, 3, 15)), ((2028, 3, 10), (2028, 3, 20))], 20),
    ("adjacent_not_dropped", 9000, (2028, 3), [((2028, 3, 1), (2028, 3, 10)), ((2028, 3, 11), (2028, 3, 20))], 20),
    ("duplicate_period", 9000, (2028, 3), [((2028, 3, 5), (2028, 3, 10)), ((2028, 3, 5), (2028, 3, 10))], 6),
    ("two_single_days_round_once", 10000, (2027, 2), [((2027, 2, 5), (2027, 2, 5)), ((2027, 2, 20), (2027, 2, 20))], 2),
    ("ends_on_last_day_of_30", 18000, (2028, 9), [((2028, 9, 15), (2028, 9, 30))], 16),
    ("crosses_month_start", 15000, (2028, 4), [((2028, 3, 25), (2028, 4, 10))], 10),
]


@pytest.mark.parametrize("name,basic,ym,periods,days", CASES, ids=[c[0] for c in CASES])
def test_boundary_traps_against_exact_arithmetic(db, name, basic, ym, periods, days):
    emp = Employee(code="T" + name[:8], full_name="Trap", department_id=1, position="p", hire_date=date(2020, 1, 1),
                   basic_salary=D(basic), daily_hours=D("8"), sync_uid="aaaaaaaa-%04d-4111-8111-111111111111" % len(name))
    db.add(emp); db.flush()
    last = max(p[1] for p in periods)
    for i, (a, b) in enumerate(periods):
        db.add(EmployeeServicePeriod(employee_id=emp.id, start_date=date(*a), end_date=date(*b), start_reason="s"))
    db.flush()
    r = prefill(db, emp.id)
    if date(*last).year == ym[0] and date(*last).month == ym[1]:
        assert r.days_worked == days
        assert r.salary.amount == printed_pounds(_expected(basic, ym[0], ym[1], days))


def test_rounding_per_part_would_be_wrong():
    assert _expected(10000, 2027, 2, 2) == D("714.29")
    assert 2 * _expected(10000, 2027, 2, 1) == D("714.28")     # the trap: round each day, then add


def test_exact_decimal_half_up_rounds_once():
    from app.clearance_net_dues import salary_due_line
    assert salary_due_line(basic_salary=D("100.005"), days_in_month=30, days_worked=30).amount == D("100.01")
    assert salary_due_line(basic_salary=D("100.004"), days_in_month=30, days_worked=30).amount == D("100.00")


def test_negative_net_is_exact_sum_never_floored_or_rerounded():
    """Only the salary line is ever fractional; it is rounded once (positive). The net is then an exact sum of
    two-decimal numbers, so a negative net needs no rounding and keeps its sign."""
    from fractions import Fraction as F
    from app.clearance_dues import ClearanceLeaveLine, ADD
    from app.clearance_net_dues import net_dues, salary_due_line
    s = salary_due_line(basic_salary=D("100.005"), days_in_month=30, days_worked=30)      # 100.01
    n = net_dues(s, ClearanceLeaveLine(ADD, F(0), D("0.00"), "x"), D("100.50"))
    assert n.net == D("-0.49") and n.debt_owed_by_employee == D("0.49") and n.settlement_open
    one_part = salary_due_line(basic_salary=D("99.99"), days_in_month=30, days_worked=10)
    assert one_part.amount == D("33.33")
